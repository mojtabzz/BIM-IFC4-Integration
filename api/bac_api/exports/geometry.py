"""One geometric model of a run for every export (IFC, drawings, meshes, BCF, Revit).

Every element is a prism: a profile polygon (with optional holes) in a local plane, extruded along the
local Z axis, placed with a 4×4 matrix in the building frame (metres, Z up, X along the grid). The site
(plot, context) is kept in site coordinates (ENU) with the frame that maps one to the other.
"""
from __future__ import annotations

import math
import uuid
from dataclasses import dataclass, field

import numpy as np

from aecpipe.architecture import buildable_area, enu_to_frame, grid_names

WALL_T = 0.30      # envelope wall thickness, outer face on the footprint line
CORE_T = 0.20      # core wall thickness, outer face on the core outline
GROUND_SLAB = 0.20
NS = uuid.UUID("6f1d3c2a-8b7e-4f0a-9c5d-2e4b6a8c0d1f")


def guid_uuid(run_id: str, element_id: str) -> uuid.UUID:
    """Deterministic per run and element, so IFC, BCF and Revit refer to the same objects."""
    return uuid.uuid5(NS, f"{run_id}:{element_id}")


@dataclass
class Elem:
    id: str
    kind: str                    # column | pedestal | beam | slab | wall | core-wall | space | footing
    ifc_class: str
    predefined: str | None
    storey: int                  # 0 = base/foundation level, 1.. = storeys
    profile: list                # outer polygon, local XY (counter-clockwise)
    depth: float                 # extrusion along local +Z
    matrix: np.ndarray           # local -> building frame
    material: str
    holes: list = field(default_factory=list)
    props: dict = field(default_factory=dict)      # extra data per kind (section, grid, area…)
    result: str = "pass"
    util: float | None = None

    def world(self, pts) -> np.ndarray:
        """Local (x, y, z) points to building-frame coordinates."""
        p = np.c_[np.asarray(pts, float), np.ones(len(pts))]
        return (self.matrix @ p.T).T[:, :3]


def _m(origin, x_axis=(1, 0, 0), z_axis=(0, 0, 1)) -> np.ndarray:
    z = np.asarray(z_axis, float)
    z /= np.linalg.norm(z)
    x = np.asarray(x_axis, float)
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    m = np.eye(4)
    m[:3, 0], m[:3, 1], m[:3, 2], m[:3, 3] = x, y, z, origin
    return m


def _rect(w, d, centred=True):
    if centred:
        return [(-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2)]
    return [(0, 0), (w, 0), (w, d), (0, d)]


def _ccw(pts):
    a = sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]))
    return list(pts) if a > 0 else list(reversed(pts))


@dataclass
class RunGeometry:
    run_id: str
    project: str
    intent: dict
    bundle: dict
    elements: list[Elem]
    levels: list[dict]            # name, z (top of structural slab), height
    frame: dict
    origin: dict
    plot_enu: list
    buildable_enu: list
    footprint: list               # building frame
    grid: dict
    context_enu: list

    def by_kind(self, *kinds):
        return [e for e in self.elements if e.kind in kinds]

    @property
    def plot(self):
        return enu_to_frame(self.plot_enu, self.frame) if self.plot_enu else []

    @property
    def buildable(self):
        return enu_to_frame(self.buildable_enu, self.frame) if self.buildable_enu else []


def build_geometry(bundle: dict, record: dict | None = None) -> RunGeometry:
    rec = record or {}
    P = bundle["intent"]
    A, St, S = P["architecture"], P["structure"], P["site"]
    status = {}
    for m in bundle["model"]["members"]:
        status[m["id"]] = (m["result"], m["util"])
    els: list[Elem] = []
    conc = St.get("concrete", "C30/37")
    slab_t = float(St.get("slab_thickness", 0.22))

    lv = bundle["architecture"]["levels"]
    levels = [{"name": "Ground" if i == 0 else (A["storeys"][i]["name"] if i < len(A["storeys"]) else "Roof"),
               "z": l["z"], "height": (lv[i + 1]["z"] - l["z"]) if i + 1 < len(lv) else 0.0}
              for i, l in enumerate(lv)]
    levels[-1]["name"] = "Roof"

    # columns and beams from the analysed model
    for m in bundle["model"]["members"]:
        a, b = np.array(m["p1"], float), np.array(m["p2"], float)
        L = float(np.linalg.norm(b - a))
        res, util = status[m["id"]]
        if m["kind"] == "column":
            els.append(Elem(m["id"], "column", "IfcColumn", "COLUMN", m["storey"], _rect(m["b"], m["h"]), L, _m(a),
                            conc, props={"section": m["section"], "b": m["b"], "h": m["h"], "grid": m["grid"]},
                            result=res, util=util))
        else:
            axis = b - a
            axis[2] = 0.0
            x_axis = np.cross((0, 0, 1), axis)
            origin = a - np.array((0, 0, m["h"] / 2))
            els.append(Elem(m["id"], "beam", "IfcBeam", "BEAM", m["storey"], _rect(m["b"], m["h"]), L,
                            _m(origin, x_axis, axis), conc, props={"section": m["section"], "b": m["b"], "h": m["h"],
                                                                   "p1": m["p1"], "p2": m["p2"]}, result=res, util=util))

    # footings (user-sized) and pedestals up to ground level
    first_cols = {m["grid"]: m for m in bundle["model"]["members"] if m["kind"] == "column" and m["storey"] == 1}
    fconc = (St.get("footings") or {}).get("concrete", "C25/30")
    for f in bundle["model"]["footings"]:
        top = -f["D"] + f["t"]
        els.append(Elem(f["id"], "footing", "IfcFooting", "PAD_FOOTING", 0, _rect(f["B"], f["L"]), f["t"],
                        _m((f["x"], f["y"], -f["D"])), fconc, props={**f}, result="review"))
        c = first_cols.get(f["grid"])
        if c and top < -0.01:
            els.append(Elem(f"PD-{f['grid']}", "pedestal", "IfcColumn", "USERDEFINED", 0, _rect(c["b"], c["h"]), -top,
                            _m((f["x"], f["y"], top)), fconc, props={"section": c["section"], "grid": f["grid"],
                                                                      "b": c["b"], "h": c["h"]}))

    fp = _ccw([tuple(p) for p in A["footprint"]])
    cores = A.get("cores", [])
    holes = [[(c["x"], c["y"]), (c["x"] + c["w"], c["y"]), (c["x"] + c["w"], c["y"] + c["d"]), (c["x"], c["y"] + c["d"])]
             for c in cores]

    # floor slabs: ground slab on grade, then one slab per level following the footprint, cores as openings
    els.append(Elem("SL-L0", "slab", "IfcSlab", "BASESLAB", 0, fp, GROUND_SLAB, _m((0, 0, -GROUND_SLAB)), conc,
                    props={"level": 0, "area": None}))
    for k in range(1, len(levels)):
        z = levels[k]["z"]
        roof = k == len(levels) - 1
        els.append(Elem(f"SL-L{k}", "slab", "IfcSlab", "ROOF" if roof else "FLOOR", k, fp, slab_t,
                        _m((0, 0, z - slab_t)), conc, holes=[] if roof else holes, props={"level": k}))

    # envelope walls per storey (outer face on the footprint), core walls full height
    n = len(fp)
    for s in range(1, len(levels)):
        z0, z1 = levels[s - 1]["z"], levels[s]["z"]
        h = z1 - z0 - slab_t
        for i in range(n):
            p, q = np.array(fp[i]), np.array(fp[(i + 1) % n])
            L = float(np.linalg.norm(q - p))
            if L < 0.05:
                continue
            d = (q - p) / L
            origin = (p[0], p[1], z0)
            prof = [(0, 0), (L, 0), (L, WALL_T), (0, WALL_T)]     # local x along the edge, y inward
            m = _m(origin, (d[0], d[1], 0), (0, 0, 1))                 # local y = left of the edge = inward
            els.append(Elem(f"W-S{s}-{i + 1}", "wall", "IfcWall", "SOLIDWALL", s, prof, h, m, "Masonry and insulation",
                            props={"length": L, "thickness": WALL_T, "height": h, "edge": i}))
    H = levels[-1]["z"]
    for c in cores:
        sides = [((c["x"], c["y"]), (c["x"] + c["w"], c["y"])), ((c["x"] + c["w"], c["y"]), (c["x"] + c["w"], c["y"] + c["d"])),
                 ((c["x"] + c["w"], c["y"] + c["d"]), (c["x"], c["y"] + c["d"])), ((c["x"], c["y"] + c["d"]), (c["x"], c["y"]))]
        for j, (p, q) in enumerate(sides):
            p, q = np.array(p, float), np.array(q, float)
            L = float(np.linalg.norm(q - p))
            d = (q - p) / L
            els.append(Elem(f"{c['id']}-W{j + 1}", "core-wall", "IfcWall", "SOLIDWALL", 1,
                            [(0, 0), (L, 0), (L, CORE_T), (0, CORE_T)], H + 1.2, _m((p[0], p[1], 0), (d[0], d[1], 0)),
                            conc, props={"core": c["id"], "kind": c["kind"], "length": L}))

    # spaces: one per storey, footprint minus cores
    from shapely.geometry import Polygon, box
    usable = Polygon(fp)
    for c in cores:
        usable = usable.difference(box(c["x"], c["y"], c["x"] + c["w"], c["y"] + c["d"]))
    for s in range(1, len(levels)):
        z0, z1 = levels[s - 1]["z"], levels[s]["z"]
        geoms = [usable] if usable.geom_type == "Polygon" else list(usable.geoms)
        for gi, gpoly in enumerate(geoms):
            outer = _ccw([tuple(p) for p in list(gpoly.exterior.coords)[:-1]])
            inner = [list(r.coords)[:-1] for r in gpoly.interiors]
            use = A["storeys"][s - 1].get("use", "residential")
            els.append(Elem(f"SP-S{s}" + (f"-{gi + 1}" if len(geoms) > 1 else ""), "space", "IfcSpace", "INTERNAL", s,
                            outer, z1 - z0 - slab_t, _m((0, 0, z0)), "", holes=inner,
                            props={"use": use, "net_area": round(gpoly.area, 2), "name": A["storeys"][s - 1]["name"]}))

    g = A["grid"]
    nx, ny = grid_names(g)
    bld = buildable_area(S["boundary"], S.get("setbacks")) if S.get("boundary") else None
    return RunGeometry(
        run_id=rec.get("id", "draft"), project=P["project"]["name"], intent=P, bundle=bundle, elements=els,
        levels=levels, frame=A.get("frame", {"x": 0, "y": 0, "angle_deg": 0}), origin=S["origin"],
        plot_enu=S.get("boundary") or [],
        buildable_enu=[list(p) for p in list(bld.exterior.coords)[:-1]] if bld is not None and not bld.is_empty else [],
        footprint=[list(p) for p in fp], grid={**g, "names_x": nx, "names_y": ny},
        context_enu=[c["footprint"] for c in S.get("context", [])],
    )


def utm_crs(lon: float, lat: float) -> int:
    zone = int((lon + 180) // 6) + 1
    return (32600 if lat >= 0 else 32700) + zone


def map_conversion(origin: dict, frame: dict) -> dict:
    """Georeferencing of the building frame: UTM eastings/northings of its origin, the direction of its
    X axis in the UTM grid, and true north in building coordinates."""
    from pyproj import Transformer

    from aecpipe.architecture import enu_to_lonlat, frame_to_enu

    epsg = utm_crs(origin["lon"], origin["lat"])
    t = Transformer.from_crs(4326, epsg, always_xy=True)
    o_enu, x_enu = frame_to_enu([[0.0, 0.0], [100.0, 0.0]], frame)
    (lon0, lat0), (lon1, lat1) = enu_to_lonlat([o_enu, x_enu], origin["lon"], origin["lat"])
    e0, n0 = t.transform(lon0, lat0)
    e1, n1 = t.transform(lon1, lat1)
    ang = math.atan2(n1 - n0, e1 - e0)
    a = math.radians(frame.get("angle_deg", 0.0))
    return {"epsg": epsg, "eastings": e0, "northings": n0, "x_axis": (math.cos(ang), math.sin(ang)),
            "true_north": (math.sin(a), math.cos(a)), "lon": lon0, "lat": lat0}
