"""Run the full pipeline from one project JSON.

    python -m aecpipe.pipeline examples/riverside.json -o out

Steps
 1. Site: ground category from Vs (NTC 2018 §3.2.2), topography factor, liquefaction screening.
 2. Structure pass 1 (fixed base): modal, lateral forces, all load cases, EC2 design.
 3. Foundations: size every isolated footing (EC7 / NTC 2018 / ASD), settlement, ks, springs;
    pile alternative where a footing exceeds the size limit; angular distortion between footings.
 4. Structure pass 2 on soil springs (soil–structure interaction), footings re-verified.
 5. Outputs: Revit build spec + pyRevit script + MCP verification plan, PLAXIS material sets + script for
    the governing footing, ETABS runner, audit-portal project JSON, summary report and full check list.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import tempfile
from pathlib import Path

from . import materials
from .checks import Check, ratio_check, summarise
from .codes import GEO_SETS
from .geotech import plaxis, site
from .geotech.piles import piles_required
from .geotech.settlement import dynamic_springs
from .geotech.shallow import design_footing, verify_footing, Footing
from .geotech.soil import SoilProfile
from .revit.spec import build_spec, mcp_verification_plan, write_script
from .structure.analysis import analyse


def _registry(P, profile):
    reg = materials.MaterialRegistry()
    b = P["building"]
    reg.use(materials.get(b.get("concrete", "C30/37")), "Columns, beams, slabs")
    reg.use(materials.get(P["materials"].get("foundation_concrete", "C25/30")), "Footings")
    reg.use(materials.get(b.get("rebar", "B450C")), "Reinforcement")
    reg.use(materials.masonry(), "Facade infill (load only)")
    for L in profile.layers:
        reg.use(materials.soil_material(L), "Site / PLAXIS soil layers")
    if P["materials"].get("revit_library", "all") == "all":
        for g in list(materials.CONCRETE_FCK) + list(materials.REBAR) + list(materials.STEEL) + list(materials.TIMBER):
            reg.use(materials.get(g), "Library")
    return reg


def _footings(P, profile, actions, defs, e_cases, approach, D, col_b, stage="S2"):
    out, checks = {}, []
    s_lim = P["foundations"].get("settlement_limit", 0.025)
    for g, cases in actions.items():
        fo, chk, det = design_footing(profile, cases, defs, e_cases, approach, D, col_b[g], s_lim,
                                      label=f"F-{g}", B_max=P["foundations"].get("B_max", 4.5), stage=stage)
        det["label"] = f"F-{g}"
        if det["status"] != "ok":
            pf = P["foundations"].get("pile", {})
            Fcd = max(1.3 * cases["G1"].V + 1.5 * cases["G2"].V + 1.5 * cases["Q"].V, 1.0)
            det["pile_alternative"] = piles_required(Fcd, profile, approach.replace("EC7-DA1", "EC7-DA1-C1"),
                                                     pf.get("diameter", 0.6), pf.get("length", 15.0), D)
        out[g] = det
        checks += chk
    return out, checks


def _angular_distortion(footings, model, stage="S2"):
    sp = model.spec
    gx, gy = sp["grid_x"], sp["grid_y"]
    nx = sp.get("grid_names_x") or [str(i + 1) for i in range(len(gx))]
    ny = sp.get("grid_names_y") or [chr(65 + i) for i in range(len(gy))]
    s = {g: d["settlement"]["total"] for g, d in footings.items()}
    worst = (0.0, "")
    for iy, a in enumerate(ny):
        for ix in range(len(nx) - 1):
            g1, g2 = f"{a}{nx[ix]}", f"{a}{nx[ix + 1]}"
            b = abs(s[g1] - s[g2]) / (gx[ix + 1] - gx[ix])
            worst = max(worst, (b, f"{g1}–{g2}"))
    for ix, n in enumerate(nx):
        for iy in range(len(ny) - 1):
            g1, g2 = f"{ny[iy]}{n}", f"{ny[iy + 1]}{n}"
            b = abs(s[g1] - s[g2]) / (gy[iy + 1] - gy[iy])
            worst = max(worst, (b, f"{g1}–{g2}"))
    return ratio_check("FND-BETA", "GEO-ANGULAR-DISTORTION", "Angular distortion between adjacent footings",
                       worst[1], worst[0] * 1000, 1000 / 500, "‰", "EN 1997-1 Annex H (1/500)", stage,
                       severity="major", nd=3, label_d=f"1/{(1 / worst[0]):,.0f}" if worst[0] else "0",
                       label_c="≤ 1/500")


def _select(checks, per_rule=3, cap=90):
    """Portal payload: every fail/review plus the most utilised passing checks of each rule."""
    keep = [c for c in checks if c.result != "pass"]
    by_rule = {}
    for c in checks:
        if c.result == "pass":
            by_rule.setdefault(c.rule, []).append(c)
    for lst in by_rule.values():
        keep += sorted(lst, key=lambda c: -(c.utilisation or 0))[:per_rule]
    return keep[:cap]


def portal_project(P, checks_geo, checks_str, info) -> dict:
    def stage_status(ch):
        return "running" if any(c.result == "fail" for c in ch) else "awaiting"
    stages = [
        {"id": "S0", "short": "Brief", "name": "Brief and code pack", "approver": "Client", "tools": ["aecpipe"],
         "status": "approved", "deliverables": ["Project input JSON", f"Code: {P['project']['code']}"], "checks": []},
        {"id": "S1", "short": "Site", "name": "Site and GIS study", "approver": "Architect", "tools": ["GIS"],
         "status": "approved", "deliverables": [f"Ground category {info['ground']['category']} (Vs,eq "
                                                f"{info['ground']['vs_eq']} m/s)", f"Topography {info['topo']['category']}"],
         "checks": []},
        {"id": "S2", "short": "Geotech", "name": "Geotechnical verifications (pre-PLAXIS)",
         "approver": "Geotechnical engineer", "tools": ["aecpipe.geotech", "PLAXIS 2D"],
         "status": stage_status(checks_geo), "deliverables": ["Footing schedule", "PLAXIS script for governing footing"],
         "checks": [c.as_portal() for c in _select(checks_geo)]},
        {"id": "S3", "short": "Architecture", "name": "Architectural design", "approver": "Architect",
         "tools": ["Revit"], "status": "not-started", "deliverables": [], "checks": []},
        {"id": "S4", "short": "Structure", "name": "Structural analysis and design", "approver":
         "Structural engineer of record", "tools": ["OpenSeesPy", "ETABS (adapter)", "EC2 design"],
         "status": stage_status(checks_str), "deliverables": ["Member schedules", "Revit build spec"],
         "checks": [c.as_portal() for c in _select(checks_str)]},
    ] + [{"id": f"S{k}", "short": s, "name": n, "approver": a, "tools": [], "status": "not-started",
          "deliverables": [], "checks": []}
         for k, s, n, a in ((5, "BIM coord.", "BIM coordination", "BIM manager"), (6, "MEP", "MEP design", "MEP engineers"),
                            (7, "Renders", "Visualization", "Client"), (8, "Permit", "Permit package", "All signatories"))]
    return {"name": P["project"]["name"] + " — pipeline run", "type": P["project"].get("type", ""),
            "jurisdiction": P["project"].get("jurisdiction", ""), "codepack": P["project"]["code"], "stages": stages}


def run(project_path: str, out_dir: str = "out") -> dict:
    """CLI entry: read a project JSON file, write every output to out_dir, return the results dict."""
    P = json.loads(Path(project_path).read_text(encoding="utf-8"))
    return execute(P, out_dir, project_file=Path(project_path).name)["results"]


def execute(P: dict, out_dir: str | None = None, project_file: str = "project.json") -> dict:
    """Run the pipeline on a project dict.

    Returns results, the full check lists, the analysed model and the Revit spec, for callers such as
    the web API. With out_dir=None the file outputs go to a temporary folder that is removed afterwards.
    """
    if out_dir is None:
        with tempfile.TemporaryDirectory() as td:
            return _execute(P, td, project_file)
    return _execute(P, out_dir, project_file)


def _execute(P: dict, out_dir: str, project_file: str) -> dict:
    out = Path(out_dir)
    for sub in ("", "revit", "plaxis", "etabs"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    code = P["project"].get("code", "NTC2018")
    approach = P["geotech"].get("approach", "NTC2018")
    profile = SoilProfile.from_dict(P["soil_profile"])
    D = P["foundations"]["depth"]

    # 1 — site
    ground = site.ground_category(profile, D)
    topo = site.topography(P["site"].get("slope_deg", 0.0), P["site"].get("ridge", False))
    seis = P["site"]["seismic"]
    site_info = {"seismic": seis, "ground_category": P["site"].get("ground_category") or ground["category"] or "C",
                 "ST": topo["ST"]}
    checks_site = [site.liquefaction_screening(profile, seis["ag_g"])]

    # 2 — structure, fixed base
    r1 = analyse(P["building"], site_info, code)
    m1 = r1["model"]
    col_b = {g: max(m1.members[f"C-{g}-S1"].section.b, m1.members[f"C-{g}-S1"].section.h) for g in m1.base_nodes}
    defs = [c for c in m1.cases]

    # 3 — foundations
    fnd1, _ = _footings(P, profile, r1["footing_actions"], defs, r1["e_cases"], approach, D, col_b)

    # 4 — structure on strain-compatible (seismic) footing springs + re-verification of the footings.
    #     Static ks (settlement-based) is kept for gravity/mat design in SAFE; the seismic model uses
    #     dynamic stiffness from Vs reduced per EN 1998-5 Table 4.1.
    alpha_S = seis["ag_g"] * r1["spectrum"]["S"]
    springs = {}
    for g, d in fnd1.items():
        f = d["footing"]
        springs[g] = dynamic_springs(profile, f["B"], f["L"], f["D"], alpha_S)
        d["springs_static"] = d.pop("springs")
        d["springs_dynamic"] = springs[g]
    r2 = analyse(P["building"], site_info, code, springs=springs)
    m2 = r2["model"]
    checks_geo = list(checks_site)
    footings = {}
    for g, det in fnd1.items():
        f = det["footing"]
        fo = Footing(f["B"], f["L"], f["D"], f["t"], f"F-{g}")
        chk, d2 = verify_footing(fo, profile, r2["footing_actions"][g], defs, r2["e_cases"], approach,
                                 P["foundations"].get("settlement_limit", 0.025))
        d2["label"] = f"F-{g}"
        d2["status"] = det["status"]
        d2["springs_static"] = d2.pop("springs")
        d2["springs_dynamic"] = springs[g]
        if "pile_alternative" in det:
            d2["pile_alternative"] = det["pile_alternative"]
            chk.append(Check(f"F-{g}-SIZE", "GEO-FOOTING-SIZE", "Isolated footing size", f"F-{g}",
                             f"> {P['foundations'].get('B_max', 4.5)} m", "pile alternative proposed", "fail",
                             "major", "Design decision", None, "S2", det["pile_alternative"]))
        footings[g] = d2
        checks_geo += chk
    checks_geo.append(_angular_distortion(footings, m2))
    ssi = {g: {"N_fixed": round(r1["footing_actions"][g]["G1"].V + r1["footing_actions"][g]["G2"].V, 1),
               "N_springs": round(r2["footing_actions"][g]["G1"].V + r2["footing_actions"][g]["G2"].V, 1)}
           for g in m2.base_nodes}
    for g, v in ssi.items():
        v["change_%"] = round(100 * (v["N_springs"] / v["N_fixed"] - 1), 1) if v["N_fixed"] else 0.0
    checks_str = r2["checks"]

    # 5 — outputs
    reg = _registry(P, profile)
    spec = build_spec(P["project"], m2, r2["design"], footings, reg, D, P.get("revit", {}),
                      foundation_concrete=P["materials"].get("foundation_concrete", "C25/30"))
    (out / "revit" / "revit_build_spec.json").write_text(json.dumps(spec, indent=1, ensure_ascii=False), encoding="utf-8")
    write_script(spec, out / "revit" / "build_revit_model.py")
    (out / "revit" / "mcp_verification.json").write_text(json.dumps(mcp_verification_plan(spec), indent=1,
                                                                    ensure_ascii=False, default=dict), encoding="utf-8")
    gov_g = max(footings, key=lambda g: footings[g]["settlement"]["total"])
    gf = footings[gov_g]
    (out / "plaxis" / "plaxis_materials.json").write_text(json.dumps(plaxis.material_sets(profile), indent=1), encoding="utf-8")
    (out / "plaxis" / f"plaxis_model_F-{gov_g}.py").write_text(
        plaxis.plaxis_script(profile, {**gf["footing"], "label": f"F-{gov_g}"}, gf["settlement"]["q_net"],
                             gf["settlement"]["total"], P["project"]["name"]), encoding="utf-8")
    (out / "etabs" / "run_etabs.py").write_text(ETABS_RUNNER.format(project=project_file), encoding="utf-8")

    all_checks = checks_geo + checks_str
    with open(out / "checks.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["stage", "id", "rule", "title", "element", "measured", "required", "result", "severity",
                    "utilisation", "clause"])
        for c in all_checks:
            w.writerow([c.stage, c.id, c.rule, c.title, c.element, c.measured, c.required, c.result, c.severity,
                        c.utilisation, c.clause])
    info = {"ground": ground, "topo": topo}
    portal = portal_project(P, checks_geo, checks_str, info)
    (out / "portal_project.json").write_text(json.dumps(portal, indent=1, ensure_ascii=False), encoding="utf-8")
    results = {
        "site": {"ground": ground, "topography": topo, "spectrum": r2["spectrum"]},
        "modal": {"fixed_base": r1["modal"], "on_springs": r2["modal"]},
        "seismic": r2["seismic"],
        "footings": footings,
        "alpha_S": round(alpha_S, 3),
        "soil_structure_interaction": ssi,
        "design": r2["design"],
        "summary": {"geotech": summarise(checks_geo), "structure": summarise(checks_str)},
        "governing_footing_for_plaxis": f"F-{gov_g}",
    }
    (out / "results.json").write_text(json.dumps(results, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    summary_md = report(P, results, checks_geo, checks_str, spec)
    (out / "summary.md").write_text(summary_md, encoding="utf-8")
    return {"results": results, "checks_geo": checks_geo, "checks_str": checks_str, "model": m2,
            "spec": spec, "footings": footings, "site_info": info, "summary_md": summary_md}


ETABS_RUNNER = '''"""Rebuild the project in ETABS through the CSI API and run it (Windows, ETABS v18+).
    python run_etabs.py path\\to\\{project}
"""
import json, sys
from aecpipe.structure.model import generate
from aecpipe.structure.etabs import EtabsAdapter

P = json.load(open(sys.argv[1] if len(sys.argv) > 1 else "{project}", encoding="utf-8"))
model = generate(P["building"])
with EtabsAdapter(attach=False) as et:
    et.build(model)
    res = et.run(P["project"]["name"].replace(" ", "_") + ".EDB")
json.dump({{c: r["react"] for c, r in res.items()}}, open("etabs_reactions.json", "w"), indent=1)
print("Reactions written to etabs_reactions.json — compare with results.json (OpenSees).")
'''


def _table(rows, head):
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join(str(x) for x in r) + " |" for r in rows]
    return "\n".join(out)


def report(P, R, cg, cs, spec) -> str:
    sg, ss = R["summary"]["geotech"], R["summary"]["structure"]
    sp = R["site"]["spectrum"]
    md = R["modal"]
    lines = [f"# {P['project']['name']} — pipeline run", "",
             f"Code: {P['project']['code']} · geotechnical approach: {P['geotech'].get('approach')} · "
             f"generated by aecpipe. Results are for review by the engineers of record.", "",
             "## Outcome", "",
             _table([["Geotechnical (S2)", sg["total"], sg["pass"], sg["review"], sg["fail"], sg["governing"]],
                     ["Structural (S4)", ss["total"], ss["pass"], ss["review"], ss["fail"], ss["governing"]]],
                    ["Stage", "Checks", "Pass", "Review", "Fail", "Highest utilisation"]), "",
             "## Site and seismic action", "",
             f"Ground category **{R['site']['ground']['category']}** (Vs,eq = {R['site']['ground']['vs_eq']} m/s), "
             f"topography {R['site']['topography']['category']} (ST = {R['site']['topography']['ST']}). "
             f"Spectrum {sp['code']}: S = {sp['S']:.2f}, TB = {sp['TB']:.3f} s, TC = {sp['TC']:.3f} s, "
             f"TD = {sp['TD']:.2f} s, q = {P['site']['seismic'].get('q')}.", "",
             _table([[d, v["T1"], v["Sd_g"], v["W"], v["Fb"]] for d, v in R["seismic"].items()],
                    ["Direction", "T1 (s)", "Sd (g)", "W (kN)", "Base shear (kN)"]), "",
             f"First-mode periods, fixed base: X {md['fixed_base']['T1']['X']:.3f} s, Y {md['fixed_base']['T1']['Y']:.3f} s; "
             f"on dynamic footing springs (G/G0 per EN 1998-5 Table 4.1, αS = {R['alpha_S']}): "
             f"X {md['on_springs']['T1']['X']:.3f} s, Y {md['on_springs']['T1']['Y']:.3f} s.", "",
             "## Footing schedule", "",
             _table([[d["label"], f"{d['footing']['B']:.2f} × {d['footing']['L']:.2f} × {d['footing']['t']:.2f}",
                      d["q_char"], f"{d['settlement']['total']*1000:.1f}", f"{d['ks_kN_m3']/1000:.1f}",
                      max((v["util"] for v in d["governing"].values()), default=""),
                      d.get("status")] for g, d in sorted(R["footings"].items())],
                    ["Footing", "B × L × t (m)", "q char (kPa)", "Settlement (mm)", "ks (MN/m³)",
                     "Bearing util.", "Status"]), "",
             f"Governing footing for the PLAXIS model: **{R['governing_footing_for_plaxis']}** "
             "(largest settlement) — see plaxis/.", "",
             "## Soil–structure interaction", "",
             "Permanent axial load at each column base, fixed base vs footing springs:", "",
             _table([[g, v["N_fixed"], v["N_springs"], v["change_%"]] for g, v in sorted(R["soil_structure_interaction"].items())],
                    ["Grid", "G fixed (kN)", "G springs (kN)", "Change (%)"]), "",
             "## Items needing attention", ""]
    for c in cg + cs:
        if c.result != "pass":
            lines.append(f"- **{c.result.upper()}** {c.element} — {c.title}: {c.measured} (required {c.required}). "
                         f"{c.clause}")
    lines += ["", "## Revit", "",
              f"{len(spec['materials'])} materials, "
              + ", ".join(f"{len(v)} {k} types" for k, v in spec["family_types"].items())
              + f"; elements: {spec['expected_counts']}. Run revit/build_revit_model.py in pyRevit, then verify "
              "through the Revit MCP server with revit/mcp_verification.json.", "",
              "## Not covered by this run", "",
              "- Punching shear and flexure of footings (EN 1992-1-1 §6.4) — structural footing design.",
              "- Second-order effects in slender columns are flagged, not computed (EN 1992-1-1 §5.8.5–5.8.8).",
              "- Capacity design (strong column / weak beam, EN 1998-1 §4.4.2.3) and joint shear.",
              "- Interaction between neighbouring footings in the settlement calculation; verify in PLAXIS 3D.",
              "- Slab design (two-way slabs) and stair cores; walls are not modelled."]
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser(description="aecpipe — building design pipeline")
    ap.add_argument("project")
    ap.add_argument("-o", "--out", default="out")
    a = ap.parse_args()
    R = run(a.project, a.out)
    print(json.dumps(R["summary"], indent=1))


if __name__ == "__main__":
    main()
