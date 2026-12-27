"""Check a design intent (bac.intent/2) before it reaches the engine, with messages a designer can act on."""
from __future__ import annotations

from shapely.geometry import Polygon

from aecpipe import materials
from aecpipe.architecture import USES, bays_in_footprint, grid_names
from aecpipe.flow import APPROACHES

CODES = {"NTC2018": "NTC 2018 (Italy)", "EC": "Eurocodes (EN 1990, EN 1998-1)"}
GROUND = ("A", "B", "C", "D", "E")
TOPOGRAPHY = ("T1", "T2", "T3", "T4")
CORE_KINDS = ("stair", "lift", "shaft")
SOIL_KINDS = ("fill", "granular", "cohesive", "rock")


def _soil(e: list, soil: dict):
    if not isinstance(soil, dict) or not isinstance(soil.get("layers"), list) or not soil["layers"]:
        e.append("site.soil: give at least one soil layer, or remove the soil profile")
        return
    _num(e, "site.soil.groundwater_depth", soil.get("groundwater_depth", 99.0), 0.0, 200.0, " m")
    total = 0.0
    for i, L in enumerate(soil["layers"]):
        p = f"site.soil.layers[{i}]"
        if not str(L.get("name", "")).strip():
            e.append(f"{p}.name: give the layer a name")
        if L.get("kind", "granular") not in SOIL_KINDS:
            e.append(f"{p}.kind: use one of {', '.join(SOIL_KINDS)}")
        if _num(e, f"{p}.thickness", L.get("thickness"), 0.1, 100.0, " m"):
            total += L["thickness"]
        for k, lo, hi, u in (("gamma", 10, 26, " kN/m³"), ("gamma_sat", 10, 26, " kN/m³"), ("phi", 0, 50, "°"),
                             ("c", 0, 500, " kPa"), ("E", 500, 5e6, " kPa"), ("nu", 0.0, 0.49, "")):
            if k in L:
                _num(e, f"{p}.{k}", L[k], lo, hi, u)
        for k, lo, hi, u in (("cu", 5, 2000, " kPa"), ("Vs", 50, 3000, " m/s"), ("N60", 0, 100, ""), ("fines", 0, 100, " %")):
            if L.get(k) is not None:
                _num(e, f"{p}.{k}", L[k], lo, hi, u)
        if L.get("kind") == "cohesive" and not L.get("cu"):
            e.append(f"{p}.cu: a cohesive layer needs its undrained strength cu")
    if total < 3.0:
        e.append(f"site.soil: the profile is {total:g} m deep; give at least 3 m (better 2× the widest footing below its base)")


def _num(errors, path, v, lo, hi, unit=""):
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        errors.append(f"{path}: must be a number")
        return False
    if not lo <= v <= hi:
        errors.append(f"{path}: {v:g}{unit} is outside {lo:g}–{hi:g}{unit}")
        return False
    return True


def _polygon(errors, path, pts, min_area=1.0):
    if not isinstance(pts, list) or len(pts) < 3 or not all(
            isinstance(p, list) and len(p) == 2 and all(isinstance(v, (int, float)) for v in p) for p in pts):
        errors.append(f"{path}: give at least three [x, y] points")
        return None
    poly = Polygon(pts)
    if not poly.is_valid:
        errors.append(f"{path}: the outline crosses itself; reorder or move the points")
        return None
    if poly.area < min_area:
        errors.append(f"{path}: the outline encloses {poly.area:.2f} m²; it needs at least {min_area:g} m²")
        return None
    return poly


def validate(P: dict) -> list[str]:
    e: list[str] = []
    if P.get("schema") != "bac.intent/2":
        return ["schema: this platform reads bac.intent/2 (site, architecture, structure); "
                "start from an example with get_example"]
    for key in ("project", "site", "architecture", "structure"):
        if not isinstance(P.get(key), dict):
            e.append(f"{key}: section is missing")
    if e:
        return e
    pr, S, A, St = P["project"], P["site"], P["architecture"], P["structure"]
    if not str(pr.get("name", "")).strip():
        e.append("project.name: give the project a name")
    if pr.get("code") not in CODES:
        e.append(f"project.code: use one of {', '.join(CODES)}")

    # ------------------------------------------------------------------ site
    o = S.get("origin") or {}
    _num(e, "site.origin.lon", o.get("lon"), -180, 180, "°")
    _num(e, "site.origin.lat", o.get("lat"), -85, 85, "°")
    if S.get("boundary") is not None:
        _polygon(e, "site.boundary", S["boundary"], 20.0)
    sb = S.get("setbacks") or {}
    if "default" in sb:
        _num(e, "site.setbacks.default", sb["default"], 0, 50, " m")
    for k, v in (sb.get("edges") or {}).items():
        if not str(k).isdigit() or (S.get("boundary") and int(k) >= len(S["boundary"])):
            e.append(f"site.setbacks.edges.{k}: not an edge of the plot boundary")
        else:
            _num(e, f"site.setbacks.edges.{k}", v, 0, 50, " m")
    for k, v in (S.get("rules") or {}).items():
        if k not in ("max_height", "max_coverage", "max_far"):
            e.append(f"site.rules.{k}: use max_height, max_coverage or max_far")
        elif v is not None:
            _num(e, f"site.rules.{k}", v, 0.01, 500)
    sei = S.get("seismic") or {}
    _num(e, "site.seismic.ag_g", sei.get("ag_g"), 0.0, 0.5, " g")
    _num(e, "site.seismic.q", sei.get("q"), 1.0, 6.5)
    if "F0" in sei:
        _num(e, "site.seismic.F0", sei["F0"], 2.0, 3.0)
    if "Tc_star" in sei:
        _num(e, "site.seismic.Tc_star", sei["Tc_star"], 0.1, 0.8, " s")
    gc = S.get("ground_category", "C")
    if gc == "auto":
        if not S.get("soil"):
            e.append("site.ground_category: 'auto' takes it from the soil profile; add one, or choose A–E")
    elif gc not in GROUND:
        e.append(f"site.ground_category: use one of {', '.join(GROUND)}, or 'auto' with a soil profile")
    if S.get("soil") is not None:
        _soil(e, S["soil"])
    G = S.get("geotech") or {}
    if G.get("approach", "NTC2018") not in APPROACHES:
        e.append(f"site.geotech.approach: use one of {', '.join(APPROACHES)}")
    if "settlement_limit" in G:
        _num(e, "site.geotech.settlement_limit", G["settlement_limit"], 0.005, 0.2, " m")
    if S.get("topography", "T1") not in TOPOGRAPHY:
        e.append(f"site.topography: use one of {', '.join(TOPOGRAPHY)}")

    # ------------------------------------------------------------------ architecture
    fr = A.get("frame") or {}
    for k in ("x", "y"):
        _num(e, f"architecture.frame.{k}", fr.get(k, 0.0), -5000, 5000, " m")
    _num(e, "architecture.frame.angle_deg", fr.get("angle_deg", 0.0), -180, 180, "°")
    fp = _polygon(e, "architecture.footprint", A.get("footprint"), 10.0)
    st = A.get("storeys")
    n = 0
    if not isinstance(st, list) or not 1 <= len(st) <= 12:
        e.append("architecture.storeys: 1 to 12 storeys")
    else:
        n = len(st)
        for i, s in enumerate(st):
            _num(e, f"architecture.storeys[{i}].height", s.get("height"), 2.4, 6.0, " m")
            if s.get("use", "residential") not in USES:
                e.append(f"architecture.storeys[{i}].use: use one of {', '.join(USES)}")
    g = A.get("grid") or {}
    grid_ok = True
    for axis in ("x", "y"):
        v = g.get(axis)
        if not isinstance(v, list) or len(v) < 2:
            e.append(f"architecture.grid.{axis}: at least two grid lines are needed")
            grid_ok = False
            continue
        spans = [v[i + 1] - v[i] for i in range(len(v) - 1)]
        if any(sp <= 0 for sp in spans):
            e.append(f"architecture.grid.{axis}: grid lines must increase")
            grid_ok = False
        elif any(not 2.0 <= sp <= 12.0 for sp in spans):
            e.append(f"architecture.grid.{axis}: spans must be 2–12 m (got {', '.join(f'{x:g}' for x in spans)})")
        if len(v) > 12:
            e.append(f"architecture.grid.{axis}: at most 12 grid lines")
        names = g.get(f"names_{axis}")
        if names is not None and (len(names) != len(v) or len(set(names)) != len(names)):
            e.append(f"architecture.grid.names_{axis}: one unique name per grid line")
            grid_ok = False
    if grid_ok and fp is not None and not bays_in_footprint(g["x"], g["y"], A["footprint"]):
        e.append("architecture.grid: the footprint covers no complete grid bay; move grid lines inside it")
    for i, c in enumerate(A.get("cores") or []):
        p = f"architecture.cores[{i}]"
        if not str(c.get("id", "")).strip():
            e.append(f"{p}.id: give the core an id")
        if c.get("kind") not in CORE_KINDS:
            e.append(f"{p}.kind: use one of {', '.join(CORE_KINDS)}")
        for k, lo, hi in (("x", -500, 500), ("y", -500, 500), ("w", 1.0, 20.0), ("d", 1.0, 20.0)):
            _num(e, f"{p}.{k}", c.get(k), lo, hi, " m")

    # ------------------------------------------------------------------ structure
    for k in ("concrete", "rebar"):
        try:
            materials.get(St.get(k, "C30/37" if k == "concrete" else "B450C"))
        except Exception:
            e.append(f"structure.{k}: unknown grade {St.get(k)!r}")
    cols = St.get("columns")
    if not isinstance(cols, list) or not cols:
        e.append("structure.columns: give at least one column size range")
    elif n:
        covered = []
        for i, c in enumerate(cols):
            r = c.get("storeys")
            if not (isinstance(r, list) and len(r) == 2 and 1 <= r[0] <= r[1] <= n):
                e.append(f"structure.columns[{i}].storeys: [first, last] within 1–{n}")
                continue
            covered += list(range(r[0], r[1] + 1))
            _num(e, f"structure.columns[{i}].b", c.get("b"), 0.25, 1.2, " m")
            _num(e, f"structure.columns[{i}].h", c.get("h"), 0.25, 1.2, " m")
        missing = sorted(set(range(1, n + 1)) - set(covered))
        if missing:
            e.append(f"structure.columns: no column size for storey {', '.join(map(str, missing))}")
        dup = sorted({x for x in covered if covered.count(x) > 1})
        if dup:
            e.append(f"structure.columns: storey {', '.join(map(str, dup))} has two column sizes")
    bm = St.get("beams") or {}
    _num(e, "structure.beams.b", bm.get("b"), 0.2, 1.0, " m")
    _num(e, "structure.beams.h", bm.get("h"), 0.25, 1.2, " m")
    _num(e, "structure.slab_thickness", St.get("slab_thickness", 0.22), 0.12, 0.4, " m")
    for k, v in (St.get("loads") or {}).items():
        _num(e, f"structure.loads.{k}", v, 0.0, 50.0)
    w = St.get("wind") or {}
    if w:
        _num(e, "structure.wind.qp", w.get("qp", 0.0), 0.0, 3.0, " kN/m²")
        _num(e, "structure.wind.cf", w.get("cf", 1.3), 0.5, 2.5)
    F = St.get("footings")
    if F:
        for k, lo, hi in (("B", 0.6, 6.0), ("L", 0.6, 6.0), ("t", 0.3, 2.0), ("depth", 0.3, 5.0)):
            _num(e, f"structure.footings.{k}", F.get(k), lo, hi, " m")
        if grid_ok:
            nx, ny = grid_names(g)
            labels = {a + b for a in ny for b in nx}
            for lab, o in (F.get("overrides") or {}).items():
                if lab not in labels:
                    e.append(f"structure.footings.overrides.{lab}: not a grid intersection")
                    continue
                for k, lo, hi in (("B", 0.6, 6.0), ("L", 0.6, 6.0), ("t", 0.3, 2.0), ("depth", 0.3, 5.0)):
                    if k in o:
                        _num(e, f"structure.footings.overrides.{lab}.{k}", o[k], lo, hi, " m")
    return e
