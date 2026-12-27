"""2D documentation of a run: site plan, foundation plan, a plan per storey, a section and an elevation,
on A3 sheets with a title block. One sheet model, several writers:

- DXF (ezdxf): model space in metres with every view, and one paper-space layout per sheet with a
  scaled viewport and the title block, on named layers (A-WALL, S-COLS, C-PROP …).
- PDF and PNG (cairo): the same sheets, ready to print or share.
- DWG: the DXF converted by ODA File Converter or LibreDWG when either is installed on the server.
"""
from __future__ import annotations

import io
import math
import os
import shutil
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from shapely.geometry import LineString, Polygon

from aecpipe.architecture import frame_to_enu
from .geometry import CORE_T, WALL_T, RunGeometry

A3 = (420.0, 297.0)              # mm, landscape
MARGIN = 10.0
TITLE_H = 34.0
SCALES = (50, 100, 200, 250, 500, 1000)

# layer: (colour index for DXF, line weight in mm, grey for PDF fill/stroke, dash)
LAYERS = {
    "C-PROP": (7, 0.50, 0.0, None), "C-SETB": (5, 0.25, 0.25, (4, 2)), "C-BLDG": (8, 0.18, 0.55, None),
    "A-GRID": (8, 0.18, 0.45, (8, 2, 1, 2)), "A-WALL": (7, 0.50, 0.0, None), "A-CORE": (7, 0.35, 0.1, None),
    "A-STAIR": (8, 0.18, 0.45, None), "A-AREA": (3, 0.18, 0.2, None), "A-ANNO": (7, 0.18, 0.15, None),
    "S-COLS": (1, 0.50, 0.0, None), "S-BEAM": (4, 0.25, 0.35, (3, 1.5)), "S-FOOT": (6, 0.35, 0.1, None),
    "S-SLAB": (7, 0.35, 0.0, None), "A-SECT": (7, 0.50, 0.0, None), "A-ELEV": (7, 0.25, 0.2, None),
    "A-LEVL": (8, 0.18, 0.4, (6, 2)), "A-HATCH": (9, 0.0, 0.86, None),
}


@dataclass
class Prim:
    kind: str                      # line | poly | circle | text | hatch
    layer: str
    pts: list = field(default_factory=list)
    closed: bool = False
    text: str = ""
    size: float = 2.5              # mm on paper (text height or circle radius)
    anchor: str = "mc"             # tl, tc, ml, mc, mr, bl, bc …
    rotation: float = 0.0
    radius: float = 0.0            # model metres for circles
    holes: list = field(default_factory=list)   # hatch holes (rings)


@dataclass
class View:
    name: str
    title: str
    prims: list[Prim] = field(default_factory=list)

    def bbox(self):
        xs, ys = [], []
        for p in self.prims:
            for x, y in p.pts:
                xs.append(x - p.radius)
                xs.append(x + p.radius)
                ys.append(y - p.radius)
                ys.append(y + p.radius)
        return min(xs), min(ys), max(xs), max(ys)


@dataclass
class Sheet:
    number: str
    title: str
    view: View
    scale: int = 100


def _poly(v: View, layer, pts, closed=True):
    v.prims.append(Prim("poly", layer, [tuple(map(float, p)) for p in pts], closed))


def _line(v: View, layer, a, b):
    v.prims.append(Prim("line", layer, [tuple(map(float, a)), tuple(map(float, b))]))


def _text(v: View, layer, at, s, size=2.5, anchor="mc", rotation=0.0):
    v.prims.append(Prim("text", layer, [tuple(map(float, at))], text=s, size=size, anchor=anchor, rotation=rotation))


def _circle(v: View, layer, c, r):
    v.prims.append(Prim("circle", layer, [tuple(map(float, c))], radius=r))


def _hatch(v: View, layer, pts, holes=()):
    v.prims.append(Prim("hatch", layer, [tuple(map(float, p)) for p in pts], True,
                        holes=[[tuple(map(float, q)) for q in h] for h in holes]))


# ------------------------------------------------------------------------------------------ views
def _grid(v: View, G: RunGeometry, bubble=0.6, ext=2.5):
    g = G.grid
    x0, x1, y0, y1 = min(g["x"]), max(g["x"]), min(g["y"]), max(g["y"])
    for x, n in zip(g["x"], g["names_x"]):
        _line(v, "A-GRID", (x, y0 - ext), (x, y1 + ext))
        _circle(v, "A-ANNO", (x, y1 + ext + bubble), bubble)
        _text(v, "A-ANNO", (x, y1 + ext + bubble), n, 3.0)
    for y, n in zip(g["y"], g["names_y"]):
        _line(v, "A-GRID", (x0 - ext, y), (x1 + ext, y))
        _circle(v, "A-ANNO", (x0 - ext - bubble, y), bubble)
        _text(v, "A-ANNO", (x0 - ext - bubble, y), n, 3.0)
    for a, b in zip(g["x"], g["x"][1:]):
        _text(v, "A-ANNO", ((a + b) / 2, y1 + ext * 0.45), f"{b - a:.2f}", 2.0)
    for a, b in zip(g["y"], g["y"][1:]):
        _text(v, "A-ANNO", (x0 - ext * 0.45, (a + b) / 2), f"{b - a:.2f}", 2.0, rotation=90)


def _rect_pts(cx, cy, w, d):
    return [(cx - w / 2, cy - d / 2), (cx + w / 2, cy - d / 2), (cx + w / 2, cy + d / 2), (cx - w / 2, cy + d / 2)]


def site_view(G: RunGeometry) -> View:
    v = View("site", "Site plan")
    for r in G.context_enu:
        _hatch(v, "A-HATCH", r)
        _poly(v, "C-BLDG", r)
    if G.plot_enu:
        _poly(v, "C-PROP", G.plot_enu)
        n = len(G.plot_enu)
        cx = sum(p[0] for p in G.plot_enu) / n
        cy = sum(p[1] for p in G.plot_enu) / n
        sb = G.intent["site"].get("setbacks") or {}
        for i in range(n):
            a, b = G.plot_enu[i], G.plot_enu[(i + 1) % n]
            d = (sb.get("edges") or {}).get(str(i), sb.get("default", 0))
            mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
            ang = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
            ang = ang + 180 if ang > 90 or ang < -90 else ang
            L = math.hypot(cx - mx, cy - my) or 1
            _text(v, "A-ANNO", (mx + (cx - mx) / L * 1.2, my + (cy - my) / L * 1.2),
                  f"{math.dist(a, b):.2f} m · setback {d:g} m", 2.0, rotation=ang)
    if G.buildable_enu:
        _poly(v, "C-SETB", G.buildable_enu)
    fp = frame_to_enu(G.footprint, G.frame)
    _hatch(v, "A-HATCH", fp)
    _poly(v, "A-WALL", fp)
    c = Polygon(fp).centroid
    M = G.bundle["architecture"]["metrics"]
    _text(v, "A-ANNO", (c.x, c.y + 1.0), G.project, 3.0)
    _text(v, "A-ANNO", (c.x, c.y - 1.2), f"{M['storeys']} storeys · {M['height_m']:.2f} m · GFA {M['gfa_m2']:.0f} m²", 2.2)
    # north arrow
    x0, y0, x1, y1 = v.bbox()
    nx, ny = x1 + 4, y1 - 4
    _poly(v, "A-ANNO", [(nx, ny + 3), (nx + 1.1, ny - 1.5), (nx, ny - 0.6), (nx - 1.1, ny - 1.5)])
    _hatch(v, "A-HATCH", [(nx, ny + 3), (nx + 1.1, ny - 1.5), (nx, ny - 0.6)])
    _text(v, "A-ANNO", (nx, ny + 4.2), "N", 3.0)
    o = G.origin
    _text(v, "A-ANNO", (x0, y0 - 3), f"Site origin {o['lat']:.6f}° N, {o['lon']:.6f}° E (WGS84) · "
                                     f"plot {M.get('plot_m2', 0):.0f} m² · coverage {(M.get('coverage') or 0) * 100:.0f} % · "
                                     f"FAR {M.get('far') or 0:.2f}", 2.0, "ml")
    return v


def foundation_view(G: RunGeometry) -> View:
    v = View("foundations", "Foundation plan")
    _grid(v, G)
    _poly(v, "S-SLAB", G.footprint)
    for e in G.by_kind("footing"):
        f = e.props
        _poly(v, "S-FOOT", _rect_pts(f["x"], f["y"], f["B"], f["L"]))
        _text(v, "A-ANNO", (f["x"], f["y"] - f["L"] / 2 - 0.45), f"{f['id']} {f['B']:.2f}×{f['L']:.2f}×{f['t']:.2f}", 1.8)
    for e in G.by_kind("pedestal"):
        x, y = e.matrix[0][3], e.matrix[1][3]
        pts = _rect_pts(x, y, e.props["b"], e.props["h"])
        _hatch(v, "A-HATCH", pts)
        _poly(v, "S-COLS", pts)
    fts = G.bundle["model"]["footings"]
    verified = fts and all(f.get("verified") for f in fts)
    geo = G.bundle.get("geotech") or {}
    _text(v, "A-ANNO", (min(G.grid["x"]), min(G.grid["y"]) - 5.0),
          (f"Footings sized by the user and verified against the soil profile ({geo.get('approach', '')}): bearing, sliding, "
           f"eccentricity, settlement (max {max((f.get('settlement_mm') or 0) for f in fts):.0f} mm). See the schedule."
           if verified else "Footings sized by the user, not verified: no soil profile. Founding depth and actions in the "
           "schedule; verify bearing, sliding and settlement with the geotechnical engineer."), 2.0, "ml")
    return v


def floor_view(G: RunGeometry, s: int) -> View:
    lv = G.levels[s - 1]
    v = View(f"plan-{s}", f"Plan, {lv['name']} (+{lv['z']:.2f})")
    _grid(v, G)
    fp = G.footprint
    outer = Polygon(fp)
    inner = outer.buffer(-WALL_T, join_style="mitre")
    _poly(v, "A-WALL", fp)
    if not inner.is_empty and inner.geom_type == "Polygon":
        ring = list(inner.exterior.coords)[:-1]
        _poly(v, "A-WALL", ring)
        _hatch(v, "A-HATCH", fp, [ring])
    for c in G.intent["architecture"].get("cores", []):
        r = [(c["x"], c["y"]), (c["x"] + c["w"], c["y"]), (c["x"] + c["w"], c["y"] + c["d"]), (c["x"], c["y"] + c["d"])]
        ri = [(c["x"] + CORE_T, c["y"] + CORE_T), (c["x"] + c["w"] - CORE_T, c["y"] + CORE_T),
              (c["x"] + c["w"] - CORE_T, c["y"] + c["d"] - CORE_T), (c["x"] + CORE_T, c["y"] + c["d"] - CORE_T)]
        _hatch(v, "A-HATCH", r, [ri])
        _poly(v, "A-CORE", r)
        _poly(v, "A-CORE", ri)
        if c["kind"] == "stair":
            n = max(2, int((c["d"] - 2 * CORE_T) / 0.28))
            for k in range(1, n):
                y = c["y"] + CORE_T + k * (c["d"] - 2 * CORE_T) / n
                _line(v, "A-STAIR", (c["x"] + CORE_T, y), (c["x"] + c["w"] / 2, y))
            _line(v, "A-STAIR", (c["x"] + c["w"] / 2, c["y"] + CORE_T), (c["x"] + c["w"] / 2, c["y"] + c["d"] - CORE_T))
        elif c["kind"] == "lift":
            _line(v, "A-STAIR", (c["x"] + CORE_T, c["y"] + CORE_T), (c["x"] + c["w"] - CORE_T, c["y"] + c["d"] - CORE_T))
            _line(v, "A-STAIR", (c["x"] + c["w"] - CORE_T, c["y"] + CORE_T), (c["x"] + CORE_T, c["y"] + c["d"] - CORE_T))
        _text(v, "A-ANNO", (c["x"] + c["w"] / 2, c["y"] + c["d"] / 2), c["id"], 2.2)
    for e in G.by_kind("column"):
        if e.storey != s:
            continue
        x, y = e.matrix[0][3], e.matrix[1][3]
        pts = _rect_pts(x, y, e.props["b"], e.props["h"])
        _hatch(v, "A-HATCH", pts)
        _poly(v, "S-COLS", pts)
    for e in G.by_kind("beam"):
        if e.storey != s:
            continue
        (ax, ay, _), (bx, by, _) = e.props["p1"], e.props["p2"]
        _line(v, "S-BEAM", (ax, ay), (bx, by))
    for e in G.by_kind("space"):
        if e.storey != s:
            continue
        c = Polygon(e.profile, e.holes).representative_point()
        _text(v, "A-AREA", (c.x, c.y + 0.5), f"{e.props['name']} · {e.props['use']}", 2.5)
        _text(v, "A-AREA", (c.x, c.y - 0.6), f"{e.props['net_area']:.1f} m² net", 2.2)
    return v


def section_view(G: RunGeometry) -> View:
    g = G.grid
    ys = g["y"]
    yc = ys[min(range(len(ys)), key=lambda i: abs(ys[i] - (ys[0] + ys[-1]) / 2))]
    name = g["names_y"][ys.index(yc)]
    v = View("section", f"Section A–A on grid line {name}")
    fp = Polygon(G.footprint)
    cut = fp.intersection(LineString([(min(g["x"]) - 50, yc), (max(g["x"]) + 50, yc)]))
    spans = [cut] if cut.geom_type == "LineString" else list(getattr(cut, "geoms", []))
    slab_t = float(G.intent["structure"].get("slab_thickness", 0.22))
    xs_all = [x for sp in spans for x, _ in sp.coords] or [min(g["x"]), max(g["x"])]
    x0, x1 = min(xs_all), max(xs_all)
    _line(v, "A-SECT", (x0 - 6, 0), (x1 + 6, 0))
    for sp in spans:
        (a, _), (b, _) = sp.coords[0], sp.coords[-1]
        a, b = min(a, b), max(a, b)
        for k, lv in enumerate(G.levels):
            if k == 0:
                _hatch(v, "A-HATCH", [(a, -0.2), (b, -0.2), (b, 0), (a, 0)])
                _poly(v, "S-SLAB", [(a, -0.2), (b, -0.2), (b, 0), (a, 0)])
                continue
            z = lv["z"]
            _hatch(v, "A-HATCH", [(a, z - slab_t), (b, z - slab_t), (b, z), (a, z)])
            _poly(v, "S-SLAB", [(a, z - slab_t), (b, z - slab_t), (b, z), (a, z)])
        for x in (a, b):
            for k in range(1, len(G.levels)):
                z0, z1 = G.levels[k - 1]["z"], G.levels[k]["z"] - slab_t
                w = WALL_T if x == a else -WALL_T
                pts = [(x, z0), (x + w, z0), (x + w, z1), (x, z1)]
                _poly(v, "A-WALL", pts)
    for e in G.by_kind("column", "pedestal"):
        x, y, z = e.matrix[0][3], e.matrix[1][3], e.matrix[2][3]
        if abs(y - yc) > 1e-6:
            continue
        b = e.props["b"]
        pts = [(x - b / 2, z), (x + b / 2, z), (x + b / 2, z + e.depth), (x - b / 2, z + e.depth)]
        _hatch(v, "A-HATCH", pts)
        _poly(v, "S-COLS", pts)
    for e in G.by_kind("beam"):
        (ax, ay, az), (bx, by, bz) = e.props["p1"], e.props["p2"]
        if abs(ay - yc) < 1e-6 and abs(by - yc) < 1e-6:
            h = e.props["h"]
            _poly(v, "S-BEAM", [(min(ax, bx), az - h), (max(ax, bx), az - h), (max(ax, bx), az), (min(ax, bx), az)])
    for e in G.by_kind("footing"):
        f = e.props
        if abs(f["y"] - yc) > 1e-6:
            continue
        pts = [(f["x"] - f["B"] / 2, -f["D"]), (f["x"] + f["B"] / 2, -f["D"]), (f["x"] + f["B"] / 2, -f["D"] + f["t"]),
               (f["x"] - f["B"] / 2, -f["D"] + f["t"])]
        _hatch(v, "A-HATCH", pts)
        _poly(v, "S-FOOT", pts)
    for lv in G.levels:
        _line(v, "A-LEVL", (x0 - 5, lv["z"]), (x1 + 5, lv["z"]))
        _text(v, "A-ANNO", (x1 + 5.4, lv["z"]), f"{lv['name']} +{lv['z']:.2f}", 2.2, "ml")
    return v


def elevation_view(G: RunGeometry) -> View:
    v = View("elevation", "South elevation (grid X towards the viewer's right)")
    xs = [p[0] for p in G.footprint]
    x0, x1 = min(xs), max(xs)
    H = G.levels[-1]["z"]
    _line(v, "A-SECT", (x0 - 6, 0), (x1 + 6, 0))
    _poly(v, "A-ELEV", [(x0, 0), (x1, 0), (x1, H), (x0, H)])
    for lv in G.levels[1:-1]:
        _line(v, "A-LEVL", (x0, lv["z"]), (x1, lv["z"]))
    for lv in G.levels:
        _text(v, "A-ANNO", (x1 + 1.0, lv["z"]), f"{lv['name']} +{lv['z']:.2f}", 2.2, "ml")
    for x in G.grid["x"]:
        if x0 - 1e-6 <= x <= x1 + 1e-6:
            _line(v, "A-GRID", (x, -1.5), (x, H + 1.5))
    for x, n in zip(G.grid["x"], G.grid["names_x"]):
        _circle(v, "A-ANNO", (x, H + 2.1), 0.6)
        _text(v, "A-ANNO", (x, H + 2.1), n, 3.0)
    return v


def sheets(G: RunGeometry) -> list[Sheet]:
    out = [Sheet("A-001", "Site plan", site_view(G)), Sheet("S-100", "Foundation plan", foundation_view(G))]
    for s in range(1, len(G.levels)):
        out.append(Sheet(f"A-1{s:02d}", G.levels[s - 1]["name"] + " plan", floor_view(G, s)))
    out += [Sheet("A-301", "Section A–A", section_view(G)), Sheet("A-201", "South elevation", elevation_view(G))]
    area = (A3[0] - 2 * MARGIN - 10, A3[1] - 2 * MARGIN - TITLE_H - 14)
    for sh in out:
        x0, y0, x1, y1 = sh.view.bbox()
        w, h = max(x1 - x0, 1), max(y1 - y0, 1)
        sh.scale = next((s for s in SCALES if w * 1000 / s <= area[0] and h * 1000 / s <= area[1]), SCALES[-1])
    return out


def _title_block(G: RunGeometry, sh: Sheet, n: int, total: int) -> list[tuple]:
    """Title block items in paper mm: (kind, data)."""
    W, H = A3
    x0, y0 = W - MARGIN - 190, MARGIN
    rec = G.bundle.get("_record", {})
    rows = [("Project", G.project), ("Sheet", f"{sh.number}  {sh.title}"),
            ("Scale", f"1:{sh.scale} (A3)"), ("Run", f"{G.run_id} · {date.today().isoformat()}"),
            ("Status", "For review by the engineers of record"),]
    items = [("rect", (MARGIN, MARGIN, W - MARGIN, H - MARGIN), 0.5), ("rect", (x0, y0, W - MARGIN, y0 + TITLE_H), 0.35)]
    for i, (k, s) in enumerate(rows):
        yy = y0 + TITLE_H - 6 - i * 6.2
        items.append(("text", (x0 + 3, yy), k, 2.0, "ml"))
        items.append(("text", (x0 + 26, yy), s, 2.6 if k in ("Project", "Sheet") else 2.2, "ml"))
    items.append(("text", (W - MARGIN - 3, y0 + 3.5), f"{n} / {total} · Building-as-Code", 1.8, "mr"))
    _ = rec
    return items


# ------------------------------------------------------------------------------------------ writers
def to_dxf(G: RunGeometry, simple: bool = False) -> bytes:
    """simple=True: R2000, model space only, no hatches or layouts (the input LibreDWG converts reliably)."""
    import ezdxf
    from ezdxf.enums import TextEntityAlignment

    doc = ezdxf.new("R2000" if simple else "R2018", setup=not simple)
    doc.header["$INSUNITS"] = 6          # metres in model space
    doc.header["$MEASUREMENT"] = 1
    for name, (col, lw, _, dash) in LAYERS.items():
        lay = doc.layers.add(name, color=col)
        lay.dxf.lineweight = int(round(lw * 100)) if lw else -3
        if dash and not simple:
            lay.dxf.linetype = "DASHED" if len(dash) == 2 else "DASHDOT"
    msp = doc.modelspace()
    al = {"mc": TextEntityAlignment.MIDDLE_CENTER, "ml": TextEntityAlignment.MIDDLE_LEFT,
          "mr": TextEntityAlignment.MIDDLE_RIGHT, "bl": TextEntityAlignment.BOTTOM_LEFT}
    shs = sheets(G)
    offset_x = 0.0
    for idx, sh in enumerate(shs, 1):
        x0, y0, x1, y1 = sh.view.bbox()
        dx, dy = offset_x - x0, -y0
        k = sh.scale / 1000.0                    # paper mm -> model metres
        for p in sh.view.prims:
            pts = [(x + dx, y + dy) for x, y in p.pts]
            a = {"layer": p.layer}
            if p.kind == "line":
                msp.add_line(pts[0], pts[1], dxfattribs=a)
            elif p.kind == "poly":
                msp.add_lwpolyline(pts, close=p.closed, dxfattribs=a)
            elif p.kind == "circle":
                msp.add_circle(pts[0], p.radius, dxfattribs=a)
            elif p.kind == "hatch":
                if simple:
                    continue
                h = msp.add_hatch(color=9, dxfattribs={"layer": "A-HATCH"})
                h.paths.add_polyline_path(pts, is_closed=True, flags=1)
                for hole in p.holes:
                    h.paths.add_polyline_path([(x + dx, y + dy) for x, y in hole], is_closed=True, flags=16)
            elif p.kind == "text":
                t = msp.add_text(p.text, height=p.size * k, rotation=p.rotation,
                                 dxfattribs={**a} if simple else {**a, "style": "OpenSans"})
                t.set_placement(pts[0], align=al.get(p.anchor, TextEntityAlignment.MIDDLE_CENTER))
        if simple:
            t = msp.add_text(f"{sh.number}  {sh.view.title}  1:{sh.scale}", height=5.0 * k, dxfattribs={"layer": "A-ANNO"})
            t.set_placement((x0 + dx, y1 + dy + 8 * k), align=TextEntityAlignment.BOTTOM_LEFT)
            offset_x += (x1 - x0) + 30.0
            continue
        # paper-space layout with a viewport on this view
        lay = doc.layouts.new(f"{sh.number} {sh.title}"[:31].replace("/", "-"))
        lay.page_setup(size=A3, margins=(0, 0, 0, 0), units="mm")
        area_w, area_h = A3[0] - 2 * MARGIN - 10, A3[1] - 2 * MARGIN - TITLE_H - 14
        cx, cy = MARGIN + 5 + area_w / 2, MARGIN + TITLE_H + 9 + area_h / 2
        vp = lay.add_viewport(center=(cx, cy), size=(area_w, area_h),
                              view_center_point=((x0 + x1) / 2 + dx, (y0 + y1) / 2 + dy), view_height=area_h * k)
        vp.dxf.status = 1
        for it in _title_block(G, sh, idx, len(shs)):
            if it[0] == "rect":
                a0, b0, a1, b1 = it[1]
                lay.add_lwpolyline([(a0, b0), (a1, b0), (a1, b1), (a0, b1)], close=True)
            else:
                t = lay.add_text(it[2], height=it[3], dxfattribs={"style": "OpenSans"})
                t.set_placement(it[1], align=al[it[4]])
        t = lay.add_text(f"{sh.view.title}  1:{sh.scale}", height=3.5, dxfattribs={"style": "OpenSans"})
        t.set_placement((MARGIN + 6, A3[1] - MARGIN - 7), align=TextEntityAlignment.MIDDLE_LEFT)
        offset_x += (x1 - x0) + 30.0
    buf = io.StringIO()
    doc.write(buf)
    return buf.getvalue().encode("utf-8")


def _cairo_sheet(ctx, G: RunGeometry, sh: Sheet, n: int, total: int, scale_px: float):
    """Draw one sheet. scale_px: device units per paper mm. Paper y grows down on the device."""
    W, H = A3
    ctx.set_source_rgb(1, 1, 1)
    ctx.paint()
    mm = lambda x, y: (x * scale_px, (H - y) * scale_px)  # noqa: E731
    x0, y0, x1, y1 = sh.view.bbox()
    area_w, area_h = W - 2 * MARGIN - 10, H - 2 * MARGIN - TITLE_H - 14
    cx, cy = MARGIN + 5 + area_w / 2, MARGIN + TITLE_H + 9 + area_h / 2
    k = 1000.0 / sh.scale                              # model metres -> paper mm
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    to = lambda x, y: mm(cx + (x - mx) * k, cy + (y - my) * k)  # noqa: E731

    def stroke(layer, lw=None):
        _, w, grey, dash = LAYERS.get(layer, (7, 0.25, 0, None))
        ctx.set_source_rgb(grey, grey, grey)
        ctx.set_line_width(max(0.1, (lw or w)) * scale_px)
        ctx.set_dash([d * scale_px for d in dash] if dash else [])
        ctx.stroke()

    for p in sorted(sh.view.prims, key=lambda q: 0 if q.kind == "hatch" else 1):
        if p.kind == "hatch":
            cairo = cairo_lib()

            ctx.new_path()
            for ring in [p.pts, *p.holes]:
                for i, (x, y) in enumerate(ring):
                    (ctx.line_to if i else ctx.move_to)(*to(x, y))
                ctx.close_path()
            ctx.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
            g = LAYERS["A-HATCH"][2]
            ctx.set_source_rgb(g, g, g)
            ctx.fill()
        elif p.kind in ("line", "poly"):
            ctx.new_path()
            for i, (x, y) in enumerate(p.pts):
                (ctx.line_to if i else ctx.move_to)(*to(x, y))
            if p.closed:
                ctx.close_path()
            stroke(p.layer)
        elif p.kind == "circle":
            ctx.new_path()
            ctx.arc(*to(*p.pts[0]), p.radius * k * scale_px, 0, 2 * math.pi)
            ctx.set_source_rgb(1, 1, 1)
            ctx.fill_preserve()
            stroke("A-ANNO", 0.25)
        elif p.kind == "text":
            _cairo_text(ctx, to(*p.pts[0]), p.text, p.size * scale_px, p.anchor, p.rotation, LAYERS.get(p.layer, (0, 0, 0.15, 0))[2])
    for it in _title_block(G, sh, n, total):
        if it[0] == "rect":
            a0, b0, a1, b1 = it[1]
            ctx.new_path()
            ctx.rectangle(*mm(a0, b1), (a1 - a0) * scale_px, (b1 - b0) * scale_px)
            ctx.set_source_rgb(0, 0, 0)
            ctx.set_line_width(it[2] * scale_px)
            ctx.set_dash([])
            ctx.stroke()
        else:
            _cairo_text(ctx, mm(*it[1]), it[2], it[3] * scale_px, it[4], 0, 0.1)
    _cairo_text(ctx, mm(MARGIN + 6, H - MARGIN - 7), f"{sh.view.title}  1:{sh.scale}", 3.5 * scale_px, "ml", 0, 0.0, bold=True)
    # scale bar
    L = next((l for l in (1, 2, 5, 10, 20, 50, 100) if l * k >= 25), 100)
    bx, by = MARGIN + 6, MARGIN + 8
    ctx.new_path()
    ctx.move_to(*mm(bx, by))
    ctx.line_to(*mm(bx + L * k, by))
    ctx.set_source_rgb(0, 0, 0)
    ctx.set_line_width(0.5 * scale_px)
    ctx.set_dash([])
    ctx.stroke()
    _cairo_text(ctx, mm(bx + L * k / 2, by + 3), f"{L} m", 2.2 * scale_px, "mc", 0, 0.0)


def cairo_lib():
    """cairocffi where the system has libcairo (Linux, macOS), else pycairo, whose Windows wheel contains cairo.
    Both offer the calls used here. ImportError when neither loads."""
    try:
        import cairocffi as cairo
    except (ImportError, OSError):
        import cairo
    return cairo


def _cairo_text(ctx, at, s, size, anchor, rotation, grey, bold=False):
    cairo = cairo_lib()

    ctx.save()
    ctx.select_font_face("DejaVu Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(size * 1.35)                      # cap height ≈ text height in mm, like CAD text
    ext = ctx.text_extents(s)
    ctx.translate(*at)
    ctx.rotate(-math.radians(rotation))
    w, h = ext[4], size                                  # x_advance
    ox = {"l": 0, "c": -w / 2, "r": -w}[anchor[1]] if len(anchor) == 2 else -w / 2
    oy = {"t": h, "m": h / 2, "b": 0}[anchor[0]] if len(anchor) == 2 else h / 2
    ctx.move_to(ox, oy)
    ctx.set_source_rgb(grey, grey, grey)
    ctx.show_text(s)
    ctx.restore()


def to_pdf(G: RunGeometry) -> bytes:
    cairo = cairo_lib()

    pt = 72 / 25.4
    buf = io.BytesIO()
    surf = cairo.PDFSurface(buf, A3[0] * pt, A3[1] * pt)
    surf.set_metadata(cairo.PDF_METADATA_TITLE, f"{G.project} — drawings, run {G.run_id}")
    surf.set_metadata(cairo.PDF_METADATA_CREATOR, "Building-as-Code")
    ctx = cairo.Context(surf)
    shs = sheets(G)
    for i, sh in enumerate(shs, 1):
        _cairo_sheet(ctx, G, sh, i, len(shs), pt)
        ctx.show_page()
    surf.finish()
    return buf.getvalue()


def to_png_zip(G: RunGeometry, dpi: int = 150) -> bytes:
    cairo = cairo_lib()

    px = dpi / 25.4
    out = io.BytesIO()
    shs = sheets(G)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for i, sh in enumerate(shs, 1):
            surf = cairo.ImageSurface(cairo.FORMAT_RGB24, int(A3[0] * px), int(A3[1] * px))
            _cairo_sheet(cairo.Context(surf), G, sh, i, len(shs), px)
            b = io.BytesIO()
            surf.write_to_png(b)
            z.writestr(f"{sh.number} {sh.title}.png".replace("/", "-"), b.getvalue())
    return out.getvalue()


def dwg_converter() -> tuple[str, str] | None:
    """('oda', path) when ODA File Converter is installed (free, opendesign.com), the reliable route.
    ('libredwg', path) only when BAC_DWG_LIBREDWG=1: LibreDWG's DXF→DWG writer is experimental and its
    files may not open in AutoCAD, so it is opt-in."""
    oda = os.environ.get("BAC_ODA_CONVERTER") or shutil.which("ODAFileConverter")
    if oda:
        return "oda", oda
    if os.environ.get("BAC_DWG_LIBREDWG") == "1":
        p = os.environ.get("BAC_DXF2DWG") or shutil.which("dxf2dwg") or "/opt/libredwg/bin/dxf2dwg"
        if Path(p).exists():
            return "libredwg", p
    return None


DWG_HELP = ("DWG needs ODA File Converter on the server (free from opendesign.com; set BAC_ODA_CONVERTER). Meanwhile, "
            "the DXF opens in AutoCAD, BricsCAD and DraftSight as it is, and the Revit add-in exports DWG sheets from Revit.")


def to_dwg(G: RunGeometry) -> bytes:
    conv = dwg_converter()
    if not conv:
        raise RuntimeError(DWG_HELP)
    kind, exe = conv
    with tempfile.TemporaryDirectory() as td:
        src, dst = Path(td) / "in", Path(td) / "out"
        src.mkdir()
        dst.mkdir()
        (src / "drawings.dxf").write_bytes(to_dxf(G, simple=kind == "libredwg"))
        if kind == "oda":
            subprocess.run([exe, str(src), str(dst), "ACAD2018", "DWG", "0", "1", "*.DXF"], check=True, timeout=180,
                           capture_output=True)
        else:
            subprocess.run([exe, "-y", "--as", "r2000", "-o", str(dst / "drawings.dwg"), str(src / "drawings.dxf")],
                           check=False, timeout=180, capture_output=True)
        out = dst / "drawings.dwg"
        if not out.exists() or out.stat().st_size < 1000:
            raise RuntimeError(f"the {kind} converter did not write a DWG")
        return out.read_bytes()
