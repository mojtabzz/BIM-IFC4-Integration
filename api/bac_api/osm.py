"""OpenStreetMap client for the GIS stage: geocode an address with Nominatim, and find building outlines
and land areas (landuse, plots, sites) around it with the Overpass API. No account or token is needed.

The calls are made by the API server, which identifies itself as the usage policies ask
(https://operations.osmfoundation.org/policies/nominatim/): a User-Agent with a contact, at most one
Nominatim request per second, and answers cached. Point it at your own instances for heavier use.

    OSM_CONTACT          an e-mail or URL for the User-Agent (please set it)
    OSM_NOMINATIM_URL    default https://nominatim.openstreetmap.org
    OSM_OVERPASS_URL     default https://overpass-api.de/api/interpreter

Data © OpenStreetMap contributors, available under the Open Database Licence (ODbL).
"""
from __future__ import annotations

import json
import math
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict
from typing import Any, Callable

from . import __version__

NOMINATIM = "https://nominatim.openstreetmap.org"
OVERPASS = "https://overpass-api.de/api/interpreter"
ATTRIBUTION = "© OpenStreetMap contributors (ODbL)"
AREA_KEYS = ("landuse", "leisure", "amenity", "place", "boundary", "man_made")


class OsmError(Exception):
    """An OpenStreetMap request failed; the message is safe to show to the user."""


Transport = Callable[[str, str, dict, bytes | None], Any]


def _urllib_transport(method: str, url: str, headers: dict, body: bytes | None):
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        hint = " (rate limited: wait a minute)" if exc.code in (429, 504) else ""
        raise OsmError(f"OpenStreetMap answered {exc.code}{hint}") from None
    except urllib.error.URLError as exc:
        raise OsmError(f"cannot reach OpenStreetMap: {exc.reason}") from None
    except json.JSONDecodeError:
        raise OsmError("OpenStreetMap sent an answer that is not JSON") from None


def _ring_area(r):
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(r, r[1:] + r[:1]))) / 2


def _join(ways: list[list[list[float]]]) -> list[list[list[float]]]:
    """Join open ways end to end into closed rings (multipolygon members)."""
    ways = [w[:] for w in ways if len(w) >= 2]
    rings = []
    while ways:
        ring = ways.pop(0)
        changed = True
        while ring[0] != ring[-1] and changed:
            changed = False
            for i, w in enumerate(ways):
                if w[0] == ring[-1]:
                    ring += w[1:]
                elif w[-1] == ring[-1]:
                    ring += w[::-1][1:]
                elif w[-1] == ring[0]:
                    ring = w[:-1] + ring
                elif w[0] == ring[0]:
                    ring = w[::-1][:-1] + ring
                else:
                    continue
                ways.pop(i)
                changed = True
                break
        if ring[0] == ring[-1] and len(ring) >= 4:
            rings.append(ring[:-1])
    return rings


def _outer(el: dict) -> list[list[float]] | None:
    """Largest outer ring of an Overpass way or multipolygon relation (out geom), as [lon, lat] points."""
    if el.get("type") == "way":
        g = [[p["lon"], p["lat"]] for p in el.get("geometry") or []]
        if len(g) >= 4 and g[0] == g[-1]:
            return g[:-1]
        return None
    if el.get("type") == "relation":
        outers = [[[p["lon"], p["lat"]] for p in m.get("geometry") or []]
                  for m in el.get("members", []) if m.get("type") == "way" and m.get("role") in ("outer", "")]
        rings = _join(outers)
        return max(rings, key=_ring_area) if rings else None
    return None


def _metres(lon, lat, lon0, lat0):
    k = math.cos(math.radians(lat0))
    return (lon - lon0) * 111320 * k, (lat - lat0) * 110540


def _distance(ring, lon0, lat0) -> float:
    """Metres from the point to the outline (0 inside)."""
    pts = [_metres(x, y, lon0, lat0) for x, y in ring]
    inside = False
    for i in range(len(pts)):
        (x1, y1), (x2, y2) = pts[i], pts[i - 1]
        if (y1 > 0) != (y2 > 0) and 0 < (x2 - x1) * (0 - y1) / (y2 - y1) + x1:
            inside = not inside
    if inside:
        return 0.0
    best = float("inf")
    for i in range(len(pts)):
        (x1, y1), (x2, y2) = pts[i], pts[(i + 1) % len(pts)]
        dx, dy = x2 - x1, y2 - y1
        L = dx * dx + dy * dy
        t = max(0.0, min(1.0, (-x1 * dx - y1 * dy) / L)) if L else 0.0
        best = min(best, math.hypot(x1 + t * dx, y1 + t * dy))
    return best


def _num(v):
    try:
        return float(str(v).replace(",", ".").split()[0].rstrip("m"))
    except (TypeError, ValueError, IndexError):
        return None


class Osm:
    def __init__(self, nominatim: str = NOMINATIM, overpass: str = OVERPASS, contact: str = "",
                 transport: Transport | None = None, min_interval: float = 1.0):
        self.nominatim = nominatim.rstrip("/")
        self.overpass = overpass
        self.contact = contact
        self.transport = transport or _urllib_transport
        self.min_interval = min_interval
        self._lock = threading.Lock()
        self._last = 0.0
        self._cache: OrderedDict[str, Any] = OrderedDict()

    @classmethod
    def from_env(cls) -> "Osm":
        env = os.environ.get
        return cls(env("OSM_NOMINATIM_URL", NOMINATIM), env("OSM_OVERPASS_URL", OVERPASS), env("OSM_CONTACT", ""))

    def status(self) -> dict:
        return {"configured": True, "nominatim": self.nominatim, "overpass": self.overpass,
                "contact_set": bool(self.contact), "attribution": ATTRIBUTION}

    @property
    def user_agent(self) -> str:
        return f"Building-as-Code/{__version__} (+{self.contact or 'https://github.com/mojtabzz/BIM-IFC4-Integration'})"

    def _get(self, key: str, fn):
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]
        out = fn()
        self._cache[key] = out
        if len(self._cache) > 256:
            self._cache.popitem(last=False)
        return out

    def _call(self, method, url, body=None):
        with self._lock:                                  # one request per second, as the policies ask
            wait = self._last + self.min_interval - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
        headers = {"User-Agent": self.user_agent, "Accept": "application/json"}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            data = urllib.parse.urlencode(body).encode("utf-8")
        return self.transport(method, url, headers, data)

    # ------------------------------------------------------------------ services
    def geocode(self, address: str, country: str = "", limit: int = 5) -> list[dict]:
        address = address.strip()
        if not 3 <= len(address) <= 300:
            raise OsmError("give an address of 3 to 300 characters")
        params = {"q": address, "format": "jsonv2", "limit": max(1, min(int(limit), 10))}
        if country:
            params["countrycodes"] = country[:2].lower()
        url = f"{self.nominatim}/search?{urllib.parse.urlencode(params)}"
        out = self._get("g:" + url, lambda: self._call("GET", url))
        if not isinstance(out, list):
            raise OsmError("unexpected Nominatim answer")
        return [{"address": h.get("display_name") or address, "lon": float(h["lon"]), "lat": float(h["lat"]),
                 "city": None, "country": country.upper() or None, "provider": "nominatim",
                 "osm": f"{h.get('osm_type')}/{h.get('osm_id')}"} for h in out if "lat" in h and "lon" in h]

    def _overpass(self, q: str) -> list[dict]:
        out = self._get("o:" + q, lambda: self._call("POST", self.overpass, {"data": q}))
        if not isinstance(out, dict) or not isinstance(out.get("elements"), list):
            raise OsmError("unexpected Overpass answer")
        return out["elements"]

    def buildings_near(self, lon: float, lat: float, radius: float = 80.0, limit: int = 60) -> list[dict]:
        _check_point(lon, lat)
        r = int(min(max(radius, 10), 300))
        q = (f"[out:json][timeout:25];(way[\"building\"](around:{r},{lat:.7f},{lon:.7f});"
             f"relation[\"building\"][\"type\"=\"multipolygon\"](around:{r},{lat:.7f},{lon:.7f}););out tags geom;")
        out = []
        for el in self._overpass(q):
            ring = _outer(el)
            if not ring:
                continue
            t = el.get("tags", {})
            levels = _num(t.get("building:levels"))
            out.append({"id": f"osm:{el['type']}/{el['id']}", "polygon": ring, "height": _num(t.get("height")),
                        "floors": int(levels) if levels else None, "class": t.get("building"), "name": t.get("name"),
                        "distance_m": round(_distance(ring, lon, lat), 1), "source": "osm"})
        out.sort(key=lambda f: f["distance_m"])
        return out[: int(min(max(limit, 1), 200))]

    def areas_near(self, lon: float, lat: float, radius: float = 40.0, limit: int = 30) -> list[dict]:
        """Land areas that can serve as a plot: the ones containing the point (landuse, site, plot …) and
        small closed areas around it."""
        _check_point(lon, lat)
        r = int(min(max(radius, 5), 200))
        around = "".join(f"way[\"{k}\"](around:{r},{lat:.7f},{lon:.7f});" for k in AREA_KEYS)
        q = (f"[out:json][timeout:25];is_in({lat:.7f},{lon:.7f})->.a;"
             f"(way(pivot.a)[~\"^({'|'.join(AREA_KEYS)})$\"~\".\"];relation(pivot.a)[~\"^({'|'.join(AREA_KEYS)})$\"~\".\"];"
             f"{around});out tags geom;")
        out, seen = [], set()
        for el in self._overpass(q):
            key = f"osm:{el['type']}/{el['id']}"
            ring = _outer(el)
            if not ring or key in seen:
                continue
            seen.add(key)
            pts = [_metres(x, y, lon, lat) for x, y in ring]
            a = _ring_area(pts)
            if not 30 <= a <= 200_000:                     # skip slivers and whole districts
                continue
            t = el.get("tags", {})
            kind = next((f"{k}={t[k]}" for k in AREA_KEYS if k in t), "area")
            out.append({"id": key, "polygon": ring, "class": kind, "name": t.get("name"), "area_m2": round(a),
                        "distance_m": round(_distance(ring, lon, lat), 1), "source": "osm-area"})
        out.sort(key=lambda f: (f["distance_m"], f["area_m2"]))
        return out[: int(min(max(limit, 1), 100))]


def _check_point(lon, lat):
    if not (isinstance(lon, (int, float)) and isinstance(lat, (int, float)) and -180 <= lon <= 180 and -85 <= lat <= 85):
        raise OsmError("lon must be −180…180 and lat −85…85")
