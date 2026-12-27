"""OpenStreetMap client against a fake transport: Nominatim and Overpass requests and answer parsing."""
import urllib.parse

import pytest

from bac_api.osm import Osm, OsmError, _join


def fake(answers, calls):
    def transport(method, url, headers, body):
        calls.append((method, url, headers, urllib.parse.parse_qs(body.decode()) if body else None))
        return answers.pop(0)
    return transport


def sq(lon, lat, d=0.0002):
    return [{"lon": lon, "lat": lat}, {"lon": lon + d, "lat": lat}, {"lon": lon + d, "lat": lat + d},
            {"lon": lon, "lat": lat + d}, {"lon": lon, "lat": lat}]


def test_geocode_with_nominatim_identifies_itself():
    calls = []
    o = Osm(contact="team@example.org", transport=fake([[{"lat": "44.4939", "lon": "11.3426", "display_name": "Via Rizzoli, Bologna",
                                                           "osm_type": "way", "osm_id": 1}]], calls), min_interval=0)
    hits = o.geocode("Via Rizzoli 1, Bologna", "IT")
    assert hits[0]["lon"] == 11.3426 and hits[0]["provider"] == "nominatim"
    method, url, headers, _ = calls[0]
    assert method == "GET" and url.startswith("https://nominatim.openstreetmap.org/search?") and "countrycodes=it" in url
    assert "team@example.org" in headers["User-Agent"]
    o.geocode("Via Rizzoli 1, Bologna", "IT")          # cached: no second request
    assert len(calls) == 1


def test_buildings_from_overpass_ways_and_relations():
    calls = []
    answer = {"elements": [
        {"type": "way", "id": 7, "tags": {"building": "apartments", "building:levels": "5", "height": "16 m"}, "geometry": sq(11.0, 44.0)},
        {"type": "relation", "id": 9, "tags": {"building": "yes", "type": "multipolygon"},
         "members": [{"type": "way", "role": "outer", "geometry": sq(11.001, 44.0)[:3]},
                     {"type": "way", "role": "outer", "geometry": sq(11.001, 44.0)[2:]}]},
        {"type": "way", "id": 8, "tags": {"building": "yes"}, "geometry": sq(11.0, 44.0)[:3]},   # open: skipped
    ]}
    o = Osm(transport=fake([answer], calls), min_interval=0)
    out = o.buildings_near(11.0001, 44.0001, radius=120)
    assert [b["id"] for b in out] == ["osm:way/7", "osm:relation/9"]
    assert out[0]["floors"] == 5 and out[0]["height"] == 16.0 and out[0]["distance_m"] == 0.0
    assert len(out[1]["polygon"]) == 4
    method, url, _, body = calls[0]
    assert method == "POST" and 'way["building"](around:120,44.0001000,11.0001000)' in body["data"][0]


def test_areas_skip_slivers_and_districts():
    big = [{"lon": 11 + dx, "lat": 44 + dy} for dx, dy in ((0, 0), (0.05, 0), (0.05, 0.05), (0, 0.05), (0, 0))]
    answer = {"elements": [{"type": "way", "id": 1, "tags": {"landuse": "residential"}, "geometry": sq(11.0, 44.0)},
                           {"type": "way", "id": 2, "tags": {"landuse": "residential"}, "geometry": big}]}
    out = Osm(transport=fake([answer], []), min_interval=0).areas_near(11.0001, 44.0001)
    assert [a["id"] for a in out] == ["osm:way/1"] and out[0]["class"] == "landuse=residential"


def test_join_and_refusals():
    assert len(_join([[[0, 0], [1, 0]], [[1, 1], [1, 0]], [[1, 1], [0, 1], [0, 0]]])[0]) == 4
    with pytest.raises(OsmError):
        Osm(transport=fake([], []), min_interval=0).buildings_near(500, 44)
    with pytest.raises(OsmError, match="unexpected"):
        Osm(transport=fake([{"oops": 1}], []), min_interval=0).buildings_near(11, 44)
