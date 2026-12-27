"""CARTO client against a fake transport: request shape, answer parsing, and refusal of unsafe names."""
import json

import pytest

from bac_api.carto import Carto, CartoError

SQUARE = {"type": "Polygon", "coordinates": [[[11.0, 44.0], [11.0002, 44.0], [11.0002, 44.0002], [11.0, 44.0002], [11.0, 44.0]]]}


def fake(answers, calls):
    def transport(method, url, headers, body):
        calls.append((method, url, headers, json.loads(body) if body else None))
        return answers.pop(0)
    return transport


def test_geocode_reads_lds_answer():
    calls = []
    c = Carto("https://gcp-europe-west1.api.carto.com/", "tok", transport=fake(
        [[{"error": None, "value": [{"formattedAddress": "Via Rizzoli 1, Bologna", "latitude": 44.494, "longitude": 11.346,
                                     "countryCode": "IT", "provider": "tomtom"}]}]], calls))
    hits = c.geocode("Via Rizzoli 1, Bologna", "it")
    assert hits == [{"address": "Via Rizzoli 1, Bologna", "lon": 11.346, "lat": 44.494, "city": None, "country": "IT",
                     "provider": "tomtom"}]
    method, url, headers, _ = calls[0]
    assert method == "GET" and url.startswith("https://gcp-europe-west1.api.carto.com/v3/lds/geocoding/geocode?")
    assert "country=IT" in url and headers["Authorization"] == "Bearer tok"


def test_buildings_use_named_parameters_and_parse_geojson():
    calls = []
    rows = {"rows": [{"id": "08b1", "geometry": json.dumps(SQUARE), "height": 12.5, "num_floors": 4, "class": "apartments",
                      "name": None, "distance_m": 3.2},
                     {"id": "08b2", "geometry": {"type": "MultiPolygon", "coordinates": [SQUARE["coordinates"]]},
                      "distance_m": 40}], "schema": [], "meta": {}}
    c = Carto("https://x.api.carto.com", "tok", transport=fake([rows], calls))
    out = c.buildings_near(11.0001, 44.0001, radius=60)
    assert [b["id"] for b in out] == ["08b1", "08b2"] and len(out[0]["polygon"]) == 4
    assert out[0]["floors"] == 4 and out[0]["height"] == 12.5
    method, url, _, body = calls[0]
    assert method == "POST" and url.endswith("/v3/sql/carto_dw/query")
    assert "@lon" in body["q"] and "`bigquery-public-data.overture_maps.building`" in body["q"]
    assert body["queryParameters"] == {"lon": 11.0001, "lat": 44.0001, "radius": 60.0, "limit": 60}


def test_unsafe_names_and_missing_setup_are_refused():
    with pytest.raises(CartoError):
        Carto("https://x", "t", parcels_table="p; DROP TABLE x")
    with pytest.raises(CartoError):
        Carto("https://x", "t", parcels_geom="geom) OR (1=1")
    with pytest.raises(CartoError, match="not configured"):
        Carto().geocode("Via Rizzoli 1")
    with pytest.raises(CartoError, match="no parcel table"):
        Carto("https://x", "t").parcels_near(11, 44)
    with pytest.raises(CartoError, match="lon must be"):
        Carto("https://x", "t").buildings_near(200, 44)
