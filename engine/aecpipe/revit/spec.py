"""Revit build specification — the tool-neutral input that feeds the Revit MCP server or the pyRevit
build script. It holds every material (with its structural asset values), every family type, the
levels, grids and element placements, and the design results to write into element parameters.

Schema: aecpipe.revit/1.0 — SI units (m, MPa, kg/m3, 1/°C).
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

DEFAULT_CONFIG = {
    # Metric library families (Revit 2024+). Change to your template's family names if different.
    "column_family": "M_Concrete-Rectangular-Column",
    "column_params": {"b": "b", "h": "h"},
    "beam_family": "M_Concrete-Rectangular Beam",
    "beam_params": {"b": "b", "h": "h"},
    "footing_family": "M_Footing-Rectangular",
    "footing_params": {"B": "Width", "L": "Length", "t": "Foundation Thickness"},
    "family_paths": {},          # optional: {"column_family": r"C:\\...\\M_Concrete-Rectangular-Column.rfa"}
    "ground_level_name": "Level 0",
}


def _mat(m) -> dict:
    d = {"name": m.revit["name"], "material_class": m.revit["material_class"],
         "structural_asset_class": m.revit["structural_asset_class"], "color_rgb": list(m.revit["color_rgb"]),
         "description": m.revit["description"], "grade": m.grade, "standard": m.standard,
         "density": m.density, "E": m.E, "nu": m.nu, "G": round(m.G, 1), "alpha": m.alpha,
         "strengths": m.strengths}
    for k in ("concrete_compression_MPa", "min_yield_MPa", "min_tensile_MPa"):
        if k in m.revit:
            d[k] = m.revit[k]
    return d


def build_spec(project: dict, model, design: dict, footings: dict, registry, D: float,
               config: dict | None = None, foundation_concrete: str | None = None) -> dict:
    cfg = {**DEFAULT_CONFIG, **(config or {})}
    conc = model.concrete
    found_conc = registry.items.get(foundation_concrete or conc.key, conc)
    levels = [{"name": cfg["ground_level_name"] if k == 0 else name, "elevation": z}
              for k, (name, z) in enumerate(model.levels)]
    lname = {k: levels[k]["name"] for k in range(len(levels))}
    sp = model.spec
    gx, gy = sp["grid_x"], sp["grid_y"]
    nx = sp.get("grid_names_x") or [str(i + 1) for i in range(len(gx))]
    ny = sp.get("grid_names_y") or [chr(65 + i) for i in range(len(gy))]
    ext = 1.5
    grids = ([{"name": n, "start": [x, min(gy) - ext], "end": [x, max(gy) + ext]} for n, x in zip(nx, gx)] +
             [{"name": n, "start": [min(gx) - ext, y], "end": [max(gx) + ext, y]} for n, y in zip(ny, gy)])

    types = {"columns": {}, "beams": {}, "floors": {}, "footings": {}}
    for s in model.sections.values():
        kind = "beams" if "BEAM" in s.name else "columns"
        types[kind][s.name] = {"name": s.name, "b": s.b, "h": s.h, "material": registry.items[s.material].revit["name"]}
    t = sp["slab_thickness"]
    fname = f"RC-SLAB {int(t*1000)} {conc.key}"
    types["floors"][fname] = {"name": fname, "thickness": t, "material": conc.revit["name"]}

    cols, beams, floors, foots, writes = [], [], [], [], []
    for mem in model.members_of("column"):
        d = design["columns"].get(mem.label, {})
        comment = f"{d.get('bars', '')} (rho {d.get('rho', 0)*100:.2f}%), NEd,max {d.get('N_max', 0):.0f} kN"
        base_offset = 0.0
        if mem.storey == 1 and mem.grid in footings:
            f = footings[mem.grid]["footing"]
            base_offset = -(f["D"] - f["t"])
        cols.append({"mark": mem.label, "type": mem.section.name, "x": mem.p1[0], "y": mem.p1[1],
                     "base_level": lname[mem.storey - 1], "top_level": lname[mem.storey],
                     "base_offset": round(base_offset, 3), "material": conc.revit["name"], "comments": comment})
        writes.append({"mark": mem.label, "Comments": comment})
    for mem in model.members_of("beam"):
        d = design["beams"].get(mem.label, {})
        comment = (f"Top {d.get('top', '')} / Bot {d.get('bottom', '')} / {d.get('stirrups', '')}; "
                   f"crit. {d.get('stirrups_critical_zone', '').split(' over')[0]}")
        beams.append({"mark": mem.label, "type": mem.section.name, "start": list(mem.p1[:2]), "end": list(mem.p2[:2]),
                      "level": lname[mem.storey], "material": conc.revit["name"], "comments": comment})
        writes.append({"mark": mem.label, "Comments": comment})
    x0, x1, y0, y1 = model.plan
    for k in range(1, len(model.levels)):
        floors.append({"mark": f"SLAB-L{k}", "type": fname, "level": lname[k],
                       "boundary": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]})
    for g, det in footings.items():
        f = det["footing"]
        tname = f"RC-PAD {int(round(f['B']*1000))}x{int(round(f['L']*1000))}x{int(round(f['t']*1000))} {found_conc.key}"
        types["footings"][tname] = {"name": tname, "B": f["B"], "L": f["L"], "t": f["t"],
                                    "material": found_conc.revit["name"]}
        nid = model.base_nodes[g]
        x, y, _ = model.nodes[nid]
        comment = (f"q_char {det['q_char']:.0f} kPa, s {det['settlement']['total']*1000:.1f} mm, "
                   f"ks {det['ks_kN_m3']/1000:.1f} MN/m3")
        foots.append({"mark": f"F-{g}", "type": tname, "x": x, "y": y, "level": lname[0],
                      "top_offset": round(-(f["D"] - f["t"]), 3), "material": found_conc.revit["name"],
                      "comments": comment})
        writes.append({"mark": f"F-{g}", "Comments": comment})

    spec = {
        "schema": "aecpipe.revit/1.0",
        "units": {"length": "m", "stress": "MPa", "density": "kg/m3", "thermal_expansion": "1/°C"},
        "project": {"name": project["name"], "code": project.get("code", "NTC2018")},
        "config": cfg,
        "materials": [_mat(m) for m in registry.items.values()],
        "material_usage": {registry.items[k].revit["name"]: sorted(v) for k, v in registry.usage.items()},
        "levels": levels,
        "grids": grids,
        "family_types": {k: list(v.values()) for k, v in types.items()},
        "elements": {"columns": cols, "beams": beams, "floors": floors, "footings": foots},
        "parameters_to_write": writes,
    }
    spec["expected_counts"] = {"Structural Columns": len(cols), "Structural Framing": len(beams),
                               "Floors": len(floors), "Structural Foundations": len(foots),
                               "Levels": len(levels), "Grids": len(grids), "Materials": len(spec["materials"])}
    return spec


def mcp_verification_plan(spec: dict) -> dict:
    """What Claude checks through the Revit MCP server after the build (read tools only), and the
    parameter writes it can apply by Mark if the design changes."""
    return {
        "read_checks": [
            {"tool_hint": "get_elements_by_category", "category": cat, "expect_count": n}
            for cat, n in spec["expected_counts"].items() if cat not in ("Levels", "Grids", "Materials")
        ] + [
            {"tool_hint": "get_parameters_values_for_element_ids", "parameter": "Mark",
             "expect_values_from": "elements.*.mark"},
            {"tool_hint": "get_parameters_values_for_element_ids", "parameter": "Structural Material",
             "expect_values_from": "elements.*.material"},
        ],
        "writes_by_mark": spec["parameters_to_write"],
        "type_summary": {k: Counter(e["type"] for e in v) for k, v in spec["elements"].items()},
    }


def write_script(spec: dict, path: Path):
    tpl = (Path(__file__).parent / "build_revit_model.py").read_text(encoding="utf-8")
    payload = json.dumps(spec, ensure_ascii=True, indent=1)
    if "'''" in payload:
        raise ValueError("Spec contains triple quotes")
    path.write_text(tpl.replace("__SPEC_JSON__", payload), encoding="utf-8")
