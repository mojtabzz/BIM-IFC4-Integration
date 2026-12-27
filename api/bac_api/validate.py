"""Check a design intent before it reaches the engine, with messages a designer can act on."""
from __future__ import annotations

CODES = {"NTC2018": "NTC 2018 (Italy)", "EC": "Eurocodes (EN 1990, EN 1998-1, EN 1997-1)"}
APPROACHES = {"NTC2018": "NTC 2018 Approccio 2", "EC7-DA1": "EC7 Design Approach 1",
              "EC7-DA2": "EC7 Design Approach 2", "EC7-DA3": "EC7 Design Approach 3", "ASD": "Allowable stress"}
SOIL_KINDS = ("granular", "cohesive", "fill", "rock")


def _num(errors, path, v, lo, hi, unit=""):
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        errors.append(f"{path}: must be a number")
        return False
    if not lo <= v <= hi:
        errors.append(f"{path}: {v}{unit} is outside {lo}–{hi}{unit}")
        return False
    return True


def validate(P: dict) -> list[str]:
    e: list[str] = []
    for key in ("project", "site", "soil_profile", "geotech", "foundations", "building"):
        if not isinstance(P.get(key), dict):
            e.append(f"{key}: section is missing")
    if e:
        return e
    pr, b, s = P["project"], P["building"], P["site"]
    if not str(pr.get("name", "")).strip():
        e.append("project.name: give the project a name")
    if pr.get("code") not in CODES:
        e.append(f"project.code: use one of {', '.join(CODES)}")
    if P["geotech"].get("approach") not in APPROACHES:
        e.append(f"geotech.approach: use one of {', '.join(APPROACHES)}")

    for axis in ("grid_x", "grid_y"):
        g = b.get(axis)
        if not isinstance(g, list) or len(g) < 2:
            e.append(f"building.{axis}: at least two grid lines are needed")
            continue
        spans = [g[i + 1] - g[i] for i in range(len(g) - 1)]
        if any(sp <= 0 for sp in spans):
            e.append(f"building.{axis}: grid lines must increase")
        elif any(not 2.0 <= sp <= 12.0 for sp in spans):
            e.append(f"building.{axis}: spans must be 2–12 m (got {', '.join(f'{x:g}' for x in spans)})")
        if len(g) > 10:
            e.append(f"building.{axis}: at most 10 grid lines")
        names = b.get(f"grid_names_{axis[-1]}")
        if names is not None and len(names) != len(g):
            e.append(f"building.grid_names_{axis[-1]}: one name per grid line")

    h = b.get("storey_heights")
    if not isinstance(h, list) or not 1 <= len(h) <= 12:
        e.append("building.storey_heights: 1 to 12 storeys")
        n = 0
    else:
        n = len(h)
        for i, v in enumerate(h):
            _num(e, f"building.storey_heights[{i}]", v, 2.4, 6.0, " m")

    cols = b.get("columns")
    if not isinstance(cols, list) or not cols:
        e.append("building.columns: give at least one column size range")
    elif n:
        covered = []
        for i, c in enumerate(cols):
            st = c.get("storeys")
            if not (isinstance(st, list) and len(st) == 2 and 1 <= st[0] <= st[1] <= n):
                e.append(f"building.columns[{i}].storeys: [first, last] within 1–{n}")
                continue
            covered += list(range(st[0], st[1] + 1))
            _num(e, f"building.columns[{i}].b", c.get("b"), 0.25, 1.2, " m")
            _num(e, f"building.columns[{i}].h", c.get("h"), 0.25, 1.2, " m")
        missing = sorted(set(range(1, n + 1)) - set(covered))
        if missing:
            e.append(f"building.columns: no column size for storey {', '.join(map(str, missing))}")
        dup = sorted({x for x in covered if covered.count(x) > 1})
        if dup:
            e.append(f"building.columns: storey {', '.join(map(str, dup))} has two column sizes")

    bm = b.get("beams", {})
    _num(e, "building.beams.b", bm.get("b"), 0.2, 1.0, " m")
    _num(e, "building.beams.h", bm.get("h"), 0.25, 1.2, " m")
    _num(e, "building.slab_thickness", b.get("slab_thickness"), 0.12, 0.4, " m")
    wl = b.get("wind_level_forces", {})
    for d in ("X", "Y"):
        if d in wl and n and len(wl[d]) != n:
            e.append(f"building.wind_level_forces.{d}: one value per storey ({n})")

    sei = s.get("seismic", {})
    _num(e, "site.seismic.ag_g", sei.get("ag_g"), 0.0, 0.5, " g")
    _num(e, "site.seismic.q", sei.get("q"), 1.0, 6.0)
    _num(e, "site.slope_deg", s.get("slope_deg", 0.0), 0.0, 45.0, "°")

    layers = P["soil_profile"].get("layers")
    if not isinstance(layers, list) or not layers:
        e.append("soil_profile.layers: at least one soil layer")
    else:
        for i, L in enumerate(layers):
            p = f"soil_profile.layers[{i}]"
            if L.get("kind") not in SOIL_KINDS:
                e.append(f"{p}.kind: use one of {', '.join(SOIL_KINDS)}")
            _num(e, f"{p}.thickness", L.get("thickness"), 0.1, 100.0, " m")
            _num(e, f"{p}.gamma", L.get("gamma"), 12.0, 25.0, " kN/m³")
            _num(e, f"{p}.phi", L.get("phi"), 0.0, 50.0, "°")
            _num(e, f"{p}.E", L.get("E"), 1000.0, 2.0e6, " kPa")
            _num(e, f"{p}.Vs", L.get("Vs"), 50.0, 3000.0, " m/s")
            if L.get("kind") == "cohesive":
                _num(e, f"{p}.cu", L.get("cu"), 5.0, 1000.0, " kPa")
        total = sum(L.get("thickness", 0) for L in layers if isinstance(L.get("thickness"), (int, float)))
        if total < 10:
            e.append(f"soil_profile.layers: the profile is {total:g} m deep; give at least 10 m")
    _num(e, "soil_profile.groundwater_depth", P["soil_profile"].get("groundwater_depth"), 0.0, 100.0, " m")
    _num(e, "foundations.depth", P["foundations"].get("depth"), 0.5, 5.0, " m")
    return e
