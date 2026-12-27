"""CARTO client for the GIS stage: geocode an address (LDS API) and find building footprints or parcels
around it (SQL API). The token stays on the server; the web app and MCP clients call the API.

Configuration (environment):

    CARTO_API_BASE_URL     your workspace's API base URL (Developers page), e.g. https://gcp-europe-west1.api.carto.com
    CARTO_API_TOKEN        an API access token with the SQL and LDS APIs allowed
    CARTO_CONNECTION       connection name (default carto_dw, the CARTO Data Warehouse, on BigQuery)
    CARTO_BUILDINGS_TABLE  default `bigquery-public-data.overture_maps.building` (Overture Maps, BigQuery)
    CARTO_PARCELS_TABLE    optional: your parcel or cadastral table on the same connection
    CARTO_PARCELS_GEOM     its geometry column (default geom)
    CARTO_PARCELS_ID       its id column (default id)

Queries use BigQuery SQL (the CARTO Data Warehouse). Every value is a named query parameter; table and
column names come only from this configuration and are checked against a strict pattern.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

IDENT = re.compile(r"^[A-Za-z0-9_\-]+(\.[A-Za-z0-9_\-]+){0,2}$")
COLUMN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
OVERTURE = "bigquery-public-data.overture_maps.building"


class CartoError(Exception):
    """A CARTO request failed; the message is safe to show to the user."""


Transport = Callable[[str, str, dict, bytes | None], Any]


def _urllib_transport(method: str, url: str, headers: dict, body: bytes | None):
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=65) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise CartoError(f"CARTO answered {exc.code}: {detail}") from None
    except urllib.error.URLError as exc:
        raise CartoError(f"cannot reach CARTO: {exc.reason}") from None


def _largest_ring(geom: Any) -> list[list[float]] | None:
    """Exterior ring of a GeoJSON Polygon, or of the largest polygon of a MultiPolygon, without the closing point."""
    if isinstance(geom, str):
        try:
            geom = json.loads(geom)
        except json.JSONDecodeError:
            return None
    if not isinstance(geom, dict):
        return None
    if geom.get("type") == "Feature":
        return _largest_ring(geom.get("geometry"))
    rings = []
    if geom.get("type") == "Polygon":
        rings = [geom["coordinates"][0]]
    elif geom.get("type") == "MultiPolygon":
        rings = [p[0] for p in geom["coordinates"]]
    if not rings:
        return None

    def area(r):
        return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(r, r[1:] + r[:1]))) / 2

    ring = [[float(x), float(y)] for x, y, *_ in max(rings, key=area)]
    return ring[:-1] if len(ring) > 3 and ring[0] == ring[-1] else ring


class Carto:
    def __init__(self, base_url: str = "", token: str = "", connection: str = "carto_dw",
                 buildings_table: str = OVERTURE, parcels_table: str = "", parcels_geom: str = "geom",
                 parcels_id: str = "id", transport: Transport | None = None):
        self.base = base_url.rstrip("/")
        self.token = token
        self.connection = connection
        self.buildings_table = buildings_table
        self.parcels_table = parcels_table
        self.parcels_geom, self.parcels_id = parcels_geom, parcels_id
        self.transport = transport or _urllib_transport
        for name in (buildings_table, parcels_table):
            if name and not IDENT.match(name):
                raise CartoError(f"table name {name!r} is not a plain project.dataset.table name")
        for col in (parcels_geom, parcels_id):
            if not COLUMN.match(col):
                raise CartoError(f"column name {col!r} is not a plain column name")
        if connection and not COLUMN.match(connection.replace("-", "_")):
            raise CartoError(f"connection name {connection!r} is not valid")

    @classmethod
    def from_env(cls) -> "Carto":
        env = os.environ.get
        return cls(env("CARTO_API_BASE_URL", ""), env("CARTO_API_TOKEN", ""), env("CARTO_CONNECTION", "carto_dw"),
                   env("CARTO_BUILDINGS_TABLE", OVERTURE), env("CARTO_PARCELS_TABLE", ""),
                   env("CARTO_PARCELS_GEOM", "geom"), env("CARTO_PARCELS_ID", "id"))

    @property
    def configured(self) -> bool:
        return bool(self.base and self.token)

    def status(self) -> dict:
        return {"configured": self.configured, "connection": self.connection,
                "buildings_table": self.buildings_table if self.configured else None,
                "parcels": bool(self.configured and self.parcels_table)}

    # ------------------------------------------------------------------ transport
    def _call(self, method: str, path: str, params: dict | None = None, body: dict | None = None):
        if not self.configured:
            raise CartoError("CARTO is not configured on this server: set CARTO_API_BASE_URL and CARTO_API_TOKEN")
        url = self.base + path + ("?" + urllib.parse.urlencode(params) if params else "")
        headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/json"}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode("utf-8")
        return self.transport(method, url, headers, data)

    def sql(self, q: str, params: dict) -> list[dict]:
        out = self._call("POST", f"/v3/sql/{urllib.parse.quote(self.connection)}/query",
                         body={"q": q, "queryParameters": params})
        if isinstance(out, dict) and isinstance(out.get("rows"), list):
            return out["rows"]
        raise CartoError("unexpected SQL API answer (no rows)")

    # ------------------------------------------------------------------ services
    def geocode(self, address: str, country: str = "", limit: int = 5) -> list[dict]:
        address = address.strip()
        if not 3 <= len(address) <= 300:
            raise CartoError("give an address of 3 to 300 characters")
        params = {"address": address, "limit": max(1, min(int(limit), 10))}
        if country:
            params["country"] = country[:2].upper()
        out = self._call("GET", "/v3/lds/geocoding/geocode", params=params)
        found = []
        for item in out if isinstance(out, list) else [out]:
            if not isinstance(item, dict):
                continue
            if item.get("error"):
                raise CartoError(f"geocoding: {item['error']}")
            for v in item.get("value") or []:
                if isinstance(v, dict) and "latitude" in v and "longitude" in v:
                    found.append({"address": v.get("formattedAddress") or address, "lon": float(v["longitude"]),
                                  "lat": float(v["latitude"]), "city": v.get("city"), "country": v.get("countryCode"),
                                  "provider": v.get("provider")})
        return found

    def buildings_near(self, lon: float, lat: float, radius: float = 80.0, limit: int = 60) -> list[dict]:
        _check_point(lon, lat)
        q = (f"SELECT id, geometry, height, num_floors, class, names.primary AS name, "
             f"ST_DISTANCE(geometry, ST_GEOGPOINT(@lon, @lat)) AS distance_m "
             f"FROM `{self.buildings_table}` "
             f"WHERE ST_DWITHIN(geometry, ST_GEOGPOINT(@lon, @lat), @radius) "
             f"ORDER BY distance_m LIMIT @limit")
        rows = self.sql(q, {"lon": float(lon), "lat": float(lat), "radius": float(min(max(radius, 10), 300)),
                            "limit": int(min(max(limit, 1), 200))})
        out = []
        for r in rows:
            ring = _largest_ring(r.get("geometry"))
            if ring and len(ring) >= 3:
                out.append({"id": str(r.get("id")), "polygon": ring, "height": r.get("height"),
                            "floors": r.get("num_floors"), "class": r.get("class"), "name": r.get("name"),
                            "distance_m": round(float(r.get("distance_m") or 0.0), 1), "source": "overture"})
        return out

    def parcels_near(self, lon: float, lat: float, radius: float = 40.0, limit: int = 20) -> list[dict]:
        if not self.parcels_table:
            raise CartoError("no parcel table configured: set CARTO_PARCELS_TABLE (and _GEOM, _ID)")
        _check_point(lon, lat)
        g, i = self.parcels_geom, self.parcels_id
        q = (f"SELECT CAST({i} AS STRING) AS id, {g} AS geometry, "
             f"ST_DISTANCE({g}, ST_GEOGPOINT(@lon, @lat)) AS distance_m "
             f"FROM `{self.parcels_table}` "
             f"WHERE ST_DWITHIN({g}, ST_GEOGPOINT(@lon, @lat), @radius) "
             f"ORDER BY distance_m LIMIT @limit")
        rows = self.sql(q, {"lon": float(lon), "lat": float(lat), "radius": float(min(max(radius, 5), 300)),
                            "limit": int(min(max(limit, 1), 100))})
        out = []
        for r in rows:
            ring = _largest_ring(r.get("geometry"))
            if ring and len(ring) >= 3:
                out.append({"id": str(r.get("id")), "polygon": ring,
                            "distance_m": round(float(r.get("distance_m") or 0.0), 1), "source": "parcels"})
        return out


def _check_point(lon, lat):
    if not (isinstance(lon, (int, float)) and isinstance(lat, (int, float)) and -180 <= lon <= 180 and -85 <= lat <= 85):
        raise CartoError("lon must be −180…180 and lat −85…85")
