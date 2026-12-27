"""Architecture model (intent schema bac.intent/2): site, footprint, storeys, grid and cores, the planning
checks on them, and the structural input the frame generator takes from them.

Coordinates
-----------
- Geographic: WGS84 longitude / latitude (degrees).
- Site (ENU): metres east / north of the site origin ``site.origin`` (local tangent plane).
- Building frame: metres along the structural grid. ``architecture.frame`` places it in the site:
  ENU = (frame.x, frame.y) + R(frame.angle_deg) · (X, Y), the angle measured from east, counter-clockwise.

The footprint, grid and cores live in the building frame, so grid lines stay axis-aligned while the
building can sit at any angle on its plot. The plot boundary lives in site coordinates.
"""
from __future__ import annotations

import math
from typing import Iterable

from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

from .checks import Check

WGS84_A = 6378137.0
WGS84_E2 = 6.69437999014e-3
TOL = 0.05  # m: a grid node this close to the footprint edge counts as on it

# Imposed floor loads by use (EN 1991-1-1 Table 6.2 / NTC 2018 Tab. 3.1.II, characteristic, kN/m²) and the
# category letter the load combinations use for ψ factors.
USES = {
    "residential": ("A", 2.0), "office": ("B", 3.0), "assembly": ("C", 4.0), "retail": ("D", 4.0),
    "storage": ("E", 6.0), "parking": ("F", 2.5),
}


# ------------------------------------------------------------------------------------------ geodesy
def _scales(lat0: float) -> tuple[float, float]:
    """Metres per degree of latitude and of longitude at lat0 (WGS84 radii of curvature)."""
    phi = math.radians(lat0)
    s2 = math.sin(phi) ** 2
    m = WGS84_A * (1 - WGS84_E2) / (1 - WGS84_E2 * s2) ** 1.5
    n = WGS84_A / math.sqrt(1 - WGS84_E2 * s2)
    return m * math.pi / 180, n * math.cos(phi) * math.pi / 180


def lonlat_to_enu(points: Iterable, lon0: float, lat0: float) -> list[list[float]]:
    my, mx = _scales(lat0)
    return [[round((lon - lon0) * mx, 3), round((lat - lat0) * my, 3)] for lon, lat in points]


def enu_to_lonlat(points: Iterable, lon0: float, lat0: float) -> list[list[float]]:
    my, mx = _scales(lat0)
    return [[round(lon0 + x / mx, 8), round(lat0 + y / my, 8)] for x, y in points]


def frame_to_enu(points: Iterable, frame: dict) -> list[list[float]]:
    a = math.radians(frame.get("angle_deg", 0.0))
    c, s = math.cos(a), math.sin(a)
    ox, oy = frame.get("x", 0.0), frame.get("y", 0.0)
    return [[ox + c * x - s * y, oy + s * x + c * y] for x, y in points]


def enu_to_frame(points: Iterable, frame: dict) -> list[list[float]]:
    a = math.radians(frame.get("angle_deg", 0.0))
    c, s = math.cos(a), math.sin(a)
    ox, oy = frame.get("x", 0.0), frame.get("y", 0.0)
    return [[c * (x - ox) + s * (y - oy), -s * (x - ox) + c * (y - oy)] for x, y in points]


# ------------------------------------------------------------------------------------------ site
def _poly(points) -> Polygon:
    p = Polygon(points)
    if not p.is_valid:
        p = p.buffer(0)
    return p


def buildable_area(boundary: list, setbacks: dict | None) -> Polygon:
    """Plot minus a strip along each boundary edge: every point stays at least the edge's setback from it.

    setbacks: {"default": d, "edges": {"<edge index>": d}}; edge i runs from vertex i to vertex i+1."""
    plot = _poly(boundary)
    sb = setbacks or {}
    d0 = float(sb.get("default", 0.0))
    per = {int(k): float(v) for k, v in (sb.get("edges") or {}).items()}
    strips = []
    n = len(boundary)
    for i in range(n):
        d = per.get(i, d0)
        if d > 0:
            strips.append(LineString([boundary[i], boundary[(i + 1) % n]]).buffer(d))
    area = plot.difference(unary_union(strips)) if strips else plot
    if area.geom_type == "MultiPolygon":
        area = max(area.geoms, key=lambda g: g.area)
    return area if not area.is_empty else Polygon()


def fit_frame(polygon_enu: list) -> dict:
    """Building frame aligned with the longest side of the polygon's minimum rotated rectangle."""
    rect = _poly(polygon_enu).minimum_rotated_rectangle
    pts = list(rect.exterior.coords)[:4]
    edges = [(pts[i], pts[(i + 1) % 4]) for i in range(4)]
    (x1, y1), (x2, y2) = max(edges, key=lambda e: math.dist(*e))
    ang = math.degrees(math.atan2(y2 - y1, x2 - x1))
    ang = (ang + 90) % 180 - 90                      # keep within ±90°, so X points roughly east
    fr = {"x": 0.0, "y": 0.0, "angle_deg": round(ang, 3)}
    local = enu_to_frame(pts, fr)
    xm, ym = min(p[0] for p in local), min(p[1] for p in local)
    ox, oy = frame_to_enu([[xm, ym]], fr)[0]
    return {"x": round(ox, 3), "y": round(oy, 3), "angle_deg": fr["angle_deg"]}


# ------------------------------------------------------------------------------------------ building
def bays_in_footprint(gx: list, gy: list, footprint: list, tol: float = TOL) -> list[list[int]]:
    """Grid bays the footprint covers: all four corners on or inside it and the bay centre inside it."""
    fp = _poly(footprint)
    grown = fp.buffer(tol, join_style="mitre")
    out = []
    for ix in range(len(gx) - 1):
        for iy in range(len(gy) - 1):
            corners = [(gx[ix + dx], gy[iy + dy]) for dx in (0, 1) for dy in (0, 1)]
            centre = Point((gx[ix] + gx[ix + 1]) / 2, (gy[iy] + gy[iy + 1]) / 2)
            if fp.contains(centre) and all(grown.covers(Point(c)) for c in corners):
                out.append([ix, iy])
    return out


def levels(storeys: list[dict]) -> list[dict]:
    z, out = 0.0, [{"name": "Base", "z": 0.0}]
    for k, s in enumerate(storeys, 1):
        z += float(s["height"])
        out.append({"name": s.get("name") if k < len(storeys) else "Roof", "z": round(z, 3)})
    return out


def metrics(P: dict) -> dict:
    """Areas, height and grid coverage of the architecture, and the plot figures if a site is given."""
    A = P["architecture"]
    g = A["grid"]
    fp = _poly(A["footprint"])
    bays = bays_in_footprint(g["x"], g["y"], A["footprint"])
    covered = unary_union([box(g["x"][ix], g["y"][iy], g["x"][ix + 1], g["y"][iy + 1]) for ix, iy in bays])
    cores = unary_union([box(c["x"], c["y"], c["x"] + c["w"], c["y"] + c["d"]) for c in A.get("cores", [])]) \
        if A.get("cores") else Polygon()
    n = len(A["storeys"])
    out = {
        "footprint_m2": round(fp.area, 1), "perimeter_m": round(fp.length, 1), "storeys": n,
        "height_m": round(sum(s["height"] for s in A["storeys"]), 2),
        "gfa_m2": round(fp.area * n, 1), "core_m2": round(cores.area * n, 1),
        "net_m2": round((fp.area - cores.area) * n, 1),
        "bays": len(bays), "grid_covered_m2": round(fp.intersection(covered).area, 1),
        "outside_grid_m2": round(fp.difference(covered).area, 2),
        "by_use": {},
    }
    for s in A["storeys"]:
        u = s.get("use", "residential")
        out["by_use"][u] = round(out["by_use"].get(u, 0.0) + fp.area - cores.area, 1)
    S = P.get("site") or {}
    if S.get("boundary"):
        plot = _poly(S["boundary"])
        out["plot_m2"] = round(plot.area, 1)
        out["buildable_m2"] = round(buildable_area(S["boundary"], S.get("setbacks")).area, 1)
        out["coverage"] = round(fp.area / plot.area, 3) if plot.area else None
        out["far"] = round(out["gfa_m2"] / plot.area, 3) if plot.area else None
    return out


def architecture_checks(P: dict, M: dict | None = None) -> list[Check]:
    """Planning and coordination checks: setbacks, height, coverage, FAR, grid coverage, core clashes."""
    A, S = P["architecture"], P.get("site") or {}
    M = M or metrics(P)
    rules = S.get("rules") or {}
    out: list[Check] = []
    stage = "A1"
    if S.get("boundary"):
        fp_enu = _poly(frame_to_enu(A["footprint"], A.get("frame", {})))
        bld = buildable_area(S["boundary"], S.get("setbacks"))
        outside = fp_enu.difference(bld.buffer(0.01, join_style="mitre"))
        worst = max((bld.exterior.distance(Point(p)) for p in fp_enu.exterior.coords
                     if not bld.buffer(0.01, join_style="mitre").covers(Point(p))), default=0.0)
        out.append(Check("ARCH-SETBACK", "ARCH-SETBACK", "Footprint within the setback lines", "Building",
                         "inside" if outside.is_empty else f"{outside.area:.1f} m² outside, up to {worst:.2f} m",
                         "inside the buildable area", "pass" if outside.is_empty else "fail", "major",
                         "Local planning rules (setbacks from the plot boundary)", None, stage))
        for key, title, val, unit in (("max_coverage", "Site coverage", M.get("coverage"), ""),
                                      ("max_far", "Floor area ratio", M.get("far"), "")):
            if rules.get(key) and val is not None:
                lim = float(rules[key])
                out.append(Check(f"ARCH-{key[4:].upper()}", f"ARCH-{key[4:].upper()}", title, "Building",
                                 f"{val:.2f}", f"≤ {lim:.2f}", "pass" if val <= lim else "fail", "major",
                                 "Local planning rules", round(val / lim, 3), stage))
    if rules.get("max_height"):
        lim = float(rules["max_height"])
        out.append(Check("ARCH-HEIGHT", "ARCH-HEIGHT", "Building height", "Building", f"{M['height_m']:.2f} m",
                         f"≤ {lim:.2f} m", "pass" if M["height_m"] <= lim else "fail", "major",
                         "Local planning rules", round(M["height_m"] / lim, 3), stage))
    if M["outside_grid_m2"] > 0.5:
        out.append(Check("ARCH-GRID-COVER", "ARCH-GRID-COVER", "Footprint covered by structural bays", "Building",
                         f"{M['outside_grid_m2']:.1f} m² outside the bays", "all floor area on bays",
                         "review", "minor", "Coordination: the slab overhangs the frame there; add grid lines, "
                         "check the cantilever, or trim the footprint", None, stage))
    g = A["grid"]
    bays = bays_in_footprint(g["x"], g["y"], A["footprint"])
    nodes = {(ix + dx, iy + dy) for ix, iy in bays for dx in (0, 1) for dy in (0, 1)}
    names_x, names_y = grid_names(g)
    fp = _poly(A["footprint"])
    for c in A.get("cores", []):
        r = box(c["x"], c["y"], c["x"] + c["w"], c["y"] + c["d"])
        hits = [f"{names_y[iy]}{names_x[ix]}" for ix, iy in sorted(nodes)
                if r.buffer(-0.01).contains(Point(g["x"][ix], g["y"][iy]))]
        inside = fp.buffer(0.01).covers(r)
        res = "pass" if not hits and inside else "review"
        out.append(Check(f"ARCH-CORE-{c['id']}", "ARCH-CORE", f"{c.get('kind', 'core').capitalize()} core placement",
                         c["id"], "clear" if res == "pass" else
                         ("columns " + ", ".join(hits) + " inside the core" if hits else "outside the footprint"),
                         "inside the footprint, no column inside", res, "minor",
                         "Coordination: cores are architectural in this model (not shear walls)", None, stage))
    return out


def grid_names(g: dict) -> tuple[list[str], list[str]]:
    nx = g.get("names_x") or [str(i + 1) for i in range(len(g["x"]))]
    ny = g.get("names_y") or [chr(65 + i) for i in range(len(g["y"]))]
    return nx, ny


# ------------------------------------------------------------------------------------------ structure
def wind_level_forces(A: dict, bays: list, wind: dict) -> dict:
    """EN 1991-1-4 simplified: F = qp · cf · width · tributary height at each level, per direction."""
    qp, cf = float(wind.get("qp", 0.0)), float(wind.get("cf", 1.3))
    if qp <= 0:
        return {}
    g = A["grid"]
    xs = [g["x"][ix + d] for ix, _ in bays for d in (0, 1)]
    ys = [g["y"][iy + d] for _, iy in bays for d in (0, 1)]
    width = {"X": max(ys) - min(ys), "Y": max(xs) - min(xs)}   # face loaded by wind along X is the Y extent
    h = [float(s["height"]) for s in A["storeys"]]
    trib = [(h[k] + (h[k + 1] if k + 1 < len(h) else 0.0)) / 2 for k in range(len(h))]
    return {d: [round(qp * cf * w * t, 1) for t in trib] for d, w in width.items()}


def structural_spec(P: dict) -> dict:
    """The frame generator's input (aecpipe.structure.model.generate) from the architecture and structure."""
    A, St = P["architecture"], P["structure"]
    g = A["grid"]
    nx, ny = grid_names(g)
    bays = bays_in_footprint(g["x"], g["y"], A["footprint"])
    if not bays:
        raise ValueError("the footprint covers no complete grid bay: move grid lines inside it")
    uses = [s.get("use", "residential") for s in A["storeys"][:-1]] or ["residential"]
    worst = max(uses, key=lambda u: USES.get(u, USES["residential"])[1])
    cat, q = USES.get(worst, USES["residential"])
    loads = {"G2_floor": 2.7, "G2_roof": 2.0, "facade_line": 7.0, "parapet_line": 2.0, "Q_roof": 0.5,
             "snow": 1.0, "Q_floor": q, **St.get("loads", {})}
    spec = {
        "grid_x": g["x"], "grid_y": g["y"], "grid_names_x": nx, "grid_names_y": ny, "bays": bays,
        "storey_heights": [float(s["height"]) for s in A["storeys"]], "use": cat,
        "concrete": St.get("concrete", "C30/37"), "rebar": St.get("rebar", "B450C"),
        "columns": St["columns"], "beams": St["beams"], "slab_thickness": St.get("slab_thickness", 0.22),
        "beam_segments": St.get("beam_segments", 4),
        "stiffness_modifiers": St.get("stiffness_modifiers", {"beam": 0.5, "column": 0.5}), "loads": loads,
    }
    wf = wind_level_forces(A, bays, St.get("wind", {}))
    if wf:
        spec["wind_level_forces"] = wf
    return spec


def footing_schedule(P: dict, base_nodes: Iterable[str]) -> list[dict]:
    """User-sized pad footings under every column base: modelled and exported, not verified here."""
    A, F = P["architecture"], P["structure"].get("footings") or {}
    if not F:
        return []
    g = A["grid"]
    nx, ny = grid_names(g)
    out = []
    for lab in sorted(base_nodes):
        iy = next(i for i, n in enumerate(ny) if lab.startswith(n) and lab[len(n):] in nx)
        ix = nx.index(lab[len(ny[iy]):])
        o = (F.get("overrides") or {}).get(lab, {})
        out.append({"id": f"F-{lab}", "grid": lab, "x": g["x"][ix], "y": g["y"][iy],
                    "B": float(o.get("B", F["B"])), "L": float(o.get("L", F["L"])), "t": float(o.get("t", F["t"])),
                    "D": float(o.get("depth", F["depth"])), "concrete": F.get("concrete", "C25/30")})
    return out


# ------------------------------------------------------------------------------------------ shaping
def auto_grid(footprint: list, target: float = 6.0, min_span: float = 3.0, max_span: float = 7.5) -> dict:
    """Grid lines for a footprint in the building frame: one at every corner coordinate, spans subdivided
    to stay within max_span and merged below min_span, so an L or U shape gets bays that follow it."""
    def axis(vals, lo, hi):
        lines = sorted({round(v, 2) for v in vals} | {round(lo, 2), round(hi, 2)})
        merged = [lines[0]]
        for v in lines[1:]:
            if v - merged[-1] < min_span and v != lines[-1]:
                continue
            if v - merged[-1] < min_span and len(merged) > 1:
                merged[-1] = v                      # the last span is short: move the previous line
                continue
            merged.append(v)
        out = [merged[0]]
        for a, b in zip(merged, merged[1:]):
            n = max(1, math.ceil((b - a) / max_span - 1e-9))
            if (b - a) / n < min_span and n > 1:
                n -= 1
            if n == 1 and (b - a) > max_span:
                n = max(1, round((b - a) / target))
            out += [round(a + (b - a) * k / n, 2) for k in range(1, n + 1)]
        return out
    xs, ys = [p[0] for p in footprint], [p[1] for p in footprint]
    gx, gy = axis(xs, min(xs), max(xs)), axis(ys, min(ys), max(ys))
    return {"x": gx, "y": gy, "names_x": [str(i + 1) for i in range(len(gx))],
            "names_y": [chr(65 + i) if i < 26 else f"A{chr(65 + i - 26)}" for i in range(len(gy))]}


def outline_to_footprint(polygon_enu: list, tolerance: float = 0.3) -> tuple[dict, list]:
    """An existing outline (for example a CARTO building footprint) as the project footprint: simplified,
    with a building frame aligned to it. Returns (frame, footprint in the frame)."""
    poly = _poly(polygon_enu).simplify(tolerance, preserve_topology=True)
    pts = [list(p) for p in list(poly.exterior.coords)[:-1]]
    frame = fit_frame(pts)
    local = [[round(x, 2), round(y, 2)] for x, y in enu_to_frame(pts, frame)]
    if Polygon(local).exterior.is_ccw is False:
        local.reverse()
    return frame, local


def place_on_site(P: dict, boundary_enu: list) -> dict:
    """Keep the footprint, grid and cores, and set them on a new plot: aligned with the plot and centred
    in its buildable area. Returns the new frame."""
    S, A = P["site"], P["architecture"]
    fr = fit_frame(boundary_enu)
    bld = buildable_area(boundary_enu, S.get("setbacks"))
    target = bld.centroid if not bld.is_empty else _poly(boundary_enu).centroid
    fp = _poly(A["footprint"])
    cx, cy = fp.centroid.x, fp.centroid.y
    a = math.radians(fr["angle_deg"])
    ox = target.x - (math.cos(a) * cx - math.sin(a) * cy)
    oy = target.y - (math.sin(a) * cx + math.cos(a) * cy)
    return {"x": round(ox, 3), "y": round(oy, 3), "angle_deg": fr["angle_deg"]}
