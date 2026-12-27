"""Input for the Revit add-in (revit-addin/): a JSON file with everything Revit needs to build the run
as native elements, in metres, in the building frame (grid axes along X and Y).

Walls are given by their centreline (Revit's default location line); beams by their top line at the level;
columns by their base point and base / top levels; floors by their outline and openings; footings by
their centre and top elevation. Each element keeps its id (Mark) and its check result (Comments).
"""
from __future__ import annotations

import json

from .. import __version__
from .geometry import CORE_T, WALL_T, RunGeometry, map_conversion

SCHEMA = "bac.revit/1"


def model(G: RunGeometry, record: dict | None = None) -> dict:
    rec = record or {}
    P = G.intent
    St = P["structure"]
    geo = map_conversion(G.origin, G.frame)
    lv = [{"name": l["name"], "elevation": round(l["z"], 4)} for l in G.levels]
    names = [l["name"] for l in G.levels]
    g = G.grid
    x0, x1, y0, y1 = min(g["x"]), max(g["x"]), min(g["y"]), max(g["y"])
    grids = [{"name": n, "start": [x, y0 - 2.0], "end": [x, y1 + 2.0]} for n, x in zip(g["names_x"], g["x"])] + \
            [{"name": n, "start": [x0 - 2.0, y], "end": [x1 + 2.0, y]} for n, y in zip(g["names_y"], g["y"])]
    res = lambda e: {"result": e.result, "utilisation": e.util}  # noqa: E731
    cols = [{"id": e.id, "grid": e.props["grid"], "base_level": names[e.storey - 1], "top_level": names[e.storey],
             "x": round(e.matrix[0][3], 4), "y": round(e.matrix[1][3], 4), "b": e.props["b"], "h": e.props["h"],
             "type": f"{e.props['b'] * 1000:.0f} x {e.props['h'] * 1000:.0f}mm", "material": e.material, **res(e)}
            for e in G.by_kind("column")]
    beams = []
    for e in G.by_kind("beam"):
        (ax, ay, az), (bx, by, bz) = e.props["p1"], e.props["p2"]
        beams.append({"id": e.id, "level": names[min(e.storey, len(names) - 1)], "start": [ax, ay], "end": [bx, by],
                      "b": e.props["b"], "h": e.props["h"], "type": f"{e.props['b'] * 1000:.0f} x {e.props['h'] * 1000:.0f}mm",
                      "material": e.material, **res(e)})
    floors = [{"id": e.id, "level": names[e.props["level"]], "outline": [list(map(float, p)) for p in e.profile],
               "openings": [[list(map(float, p)) for p in h] for h in e.holes], "thickness": round(e.depth, 4),
               "kind": e.predefined.lower(), "material": e.material} for e in G.by_kind("slab")]
    walls = []
    for e in G.by_kind("wall", "core-wall"):
        t = WALL_T if e.kind == "wall" else CORE_T
        a = e.world([(0, t / 2, 0)])[0]
        b = e.world([(e.props["length"], t / 2, 0)])[0]
        walls.append({"id": e.id, "kind": "envelope" if e.kind == "wall" else "core",
                      "base_level": names[e.storey - 1] if e.kind == "wall" else names[0],
                      "start": [round(a[0], 4), round(a[1], 4)], "end": [round(b[0], 4), round(b[1], 4)],
                      "thickness": t, "height": round(e.depth, 4), "structural": False,
                      **({"core": e.props["core"]} if e.kind == "core-wall" else {})})
    footings = [{"id": f["id"], "grid": f["grid"], "x": f["x"], "y": f["y"], "B": f["B"], "L": f["L"], "t": f["t"],
                 "top_elevation": round(-f["D"] + f["t"], 4), "material": f.get("concrete", "C25/30"),
                 "N_design_kN": f.get("N_design"), "settlement_mm": f.get("settlement_mm"), "result": f.get("result"), "utilisation": f.get("util"),
                 "verified": bool(f.get("verified"))} for f in G.bundle["model"]["footings"]]
    rooms = []
    from shapely.geometry import Polygon
    for e in G.by_kind("space"):
        pt = Polygon(e.profile, e.holes).representative_point()
        rooms.append({"level": names[e.storey - 1], "name": e.props["name"], "use": e.props["use"],
                      "point": [round(pt.x, 3), round(pt.y, 3)], "net_area": e.props["net_area"]})
    return {
        "schema": SCHEMA, "exporter": f"Building-as-Code {__version__}", "units": "metres",
        "project": {"name": G.project, "run_id": rec.get("id", G.run_id), "bundle_hash": rec.get("bundle_hash", ""),
                    "code": P["project"].get("code"), "address": P["site"].get("address", "")},
        "georeference": {"epsg": geo["epsg"], "eastings": round(geo["eastings"], 3), "northings": round(geo["northings"], 3),
                         "angle_to_true_north_deg": round(-G.frame.get("angle_deg", 0.0), 4),
                         "latitude": round(geo["lat"], 8), "longitude": round(geo["lon"], 8)},
        "materials": sorted({St.get("concrete", "C30/37"), (St.get("footings") or {}).get("concrete", "C25/30")}),
        "levels": lv, "grids": grids, "columns": cols, "beams": beams, "floors": floors, "walls": walls,
        "footings": footings, "rooms": rooms,
        "notes": ["Footings are sized by the user" + (" and verified against the soil profile." if all(
                      f.get("verified") for f in G.bundle["model"]["footings"]) else "; no soil profile, so not verified."),
                  "Cores are architectural walls, not shear walls, in this model."],
    }


def to_json(G: RunGeometry, record: dict | None = None) -> bytes:
    return json.dumps(model(G, record), indent=1, ensure_ascii=False).encode("utf-8")
