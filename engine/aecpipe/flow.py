"""Design run for the platform (intent schema bac.intent/2): architecture checks, then the structure
generated from the architecture, analysed on fixed supports, then the geotechnical validation.

Footings are sized by the user. With a soil profile on the site (site.soil), the run verifies them:
ground category from Vs and liquefaction screening for the site; bearing (drained and undrained),
sliding, eccentricity, settlement, no uplift under quasi-permanent loads, weaker layers below the base,
and angular distortion between neighbours, to EN 1997-1 / NTC 2018 with the chosen design approach.
Without a soil profile, the footings are flagged for the geotechnical engineer with their actions.
"""
from __future__ import annotations

from . import architecture as arch
from .checks import Check, ratio_check, summarise
from .geotech import site as geosite
from .geotech.shallow import Footing, verify_footing
from .geotech.soil import SoilProfile
from .structure import solver
from .structure.analysis import analyse

APPROACHES = ("NTC2018", "EC7-DA1", "EC7-DA2", "EC7-DA3", "ASD")

ST = {"T1": 1.0, "T2": 1.2, "T3": 1.2, "T4": 1.4}  # NTC 2018 Tab. 3.2.V / EC8 Annex A (crest values)


def _reactions(r: dict, m) -> dict:
    """Characteristic actions per load case and the design envelope (ULS and seismic) at each column base.
    N is compression (kN); H and M are the actions on the footing (kN, kNm)."""
    res = r["results"]
    out = {}
    for g in m.base_nodes:
        ch = {}
        for cs in m.cases:
            v = res[cs.name]["react"][g]
            ch[cs.name] = {"N": round(v[2], 1), "Hx": round(-v[0], 1), "Hy": round(-v[1], 1),
                           "Mx": round(-v[3], 1), "My": round(-v[4], 1)}
        env = {}
        for kind, flag in (("uls", False), ("seismic", True)):
            rows = []
            for name, f, is_seis in r["combos"]:
                if is_seis != flag:
                    continue
                v = solver.combine(res, f, "react", g)
                rows.append((name, v[2], -v[0], -v[1], -v[3], -v[4]))
            if rows:
                hi, lo = max(rows, key=lambda x: x[1]), min(rows, key=lambda x: x[1])
                env[kind] = {"N_max": round(hi[1], 1), "combo_N_max": hi[0], "N_min": round(lo[1], 1),
                             "combo_N_min": lo[0],
                             "H_max": round(max((x[2] ** 2 + x[3] ** 2) ** 0.5 for x in rows), 1),
                             "M_max": round(max(max(abs(x[4]), abs(x[5])) for x in rows), 1)}
        out[g] = {"characteristic": ch, **env}
    return out


def angular_distortion(footings: list[dict], settle: dict, spec: dict, stage: str = "G2") -> Check | None:
    """Largest differential settlement over span between neighbouring footings on a grid line."""
    gx, gy = spec["grid_x"], spec["grid_y"]
    nx, ny = spec["grid_names_x"], spec["grid_names_y"]
    have = {f["grid"] for f in footings}
    worst = (0.0, "")
    for iy, a in enumerate(ny):
        for ix in range(len(nx) - 1):
            g1, g2 = f"{a}{nx[ix]}", f"{a}{nx[ix + 1]}"
            if g1 in have and g2 in have:
                worst = max(worst, (abs(settle[g1] - settle[g2]) / (gx[ix + 1] - gx[ix]), f"{g1}–{g2}"))
    for ix, n in enumerate(nx):
        for iy in range(len(ny) - 1):
            g1, g2 = f"{ny[iy]}{n}", f"{ny[iy + 1]}{n}"
            if g1 in have and g2 in have:
                worst = max(worst, (abs(settle[g1] - settle[g2]) / (gy[iy + 1] - gy[iy]), f"{g1}–{g2}"))
    if not worst[1]:
        return None
    return ratio_check("FND-BETA", "GEO-ANGULAR-DISTORTION", "Angular distortion between adjacent footings",
                       worst[1], worst[0] * 1000, 1000 / 500, "‰", "EN 1997-1 Annex H (1/500)", stage,
                       severity="major", nd=3, label_d=f"1/{(1 / worst[0]):,.0f}" if worst[0] else "0",
                       label_c="≤ 1/500")


def geotech(P: dict, r: dict, footings: list[dict]) -> tuple[list[Check], dict]:
    """Geotechnical validation of the user-sized footings against the site's soil profile."""
    S = P["site"]
    G = S.get("geotech") or {}
    approach = G.get("approach", "NTC2018")
    profile = SoilProfile.from_dict(S["soil"])
    m = r["model"]
    checks: list[Check] = [geosite.liquefaction_screening(profile, S["seismic"]["ag_g"], stage="G1")]
    details, settle = {}, {}
    for f in footings:
        fo = Footing(f["B"], f["L"], f["D"], f["t"], f["id"])
        chk, d = verify_footing(fo, profile, r["footing_actions"][f["grid"]], list(m.cases), r["e_cases"], approach,
                                float(G.get("settlement_limit", 0.025)), stage="G2")
        checks += chk
        settle[f["grid"]] = d["settlement"]["total"]
        details[f["grid"]] = {"q_char": d["q_char"], "Vk_max": d["Vk_max"], "settlement_mm": round(d["settlement"]["total"] * 1000, 1),
                              "ks_kN_m3": d["ks_kN_m3"], "governing": d["governing"]}
    beta = angular_distortion(footings, settle, m.spec)
    if beta:
        checks.append(beta)
    return checks, {"approach": approach, "footings": details}


def design(P: dict) -> dict:
    """Run architecture checks, the fixed-base structural analysis and the geotechnical validation."""
    M = arch.metrics(P)
    checks_arch = arch.architecture_checks(P, M)
    spec = arch.structural_spec(P)
    S = P["site"]
    seis = S["seismic"]
    ground, checks_site = None, []
    gc = S.get("ground_category", "C")
    if S.get("soil"):
        profile = SoilProfile.from_dict(S["soil"])
        D = float((P["structure"].get("footings") or {}).get("depth", 1.5))
        ground = geosite.ground_category(profile, D)
        if gc in (None, "", "auto"):
            gc = ground["category"] or "C"
        elif ground["category"] and ground["category"] != gc:
            checks_site.append(Check("SITE-GROUND", "GEO-GROUND-CATEGORY", "Ground category against the soil profile", "Site",
                                     f"input {gc}; profile gives {ground['category']} (Vs,eq {ground['vs_eq']} m/s)",
                                     "consistent", "review", "major", ground.get("clause", "NTC 2018 §3.2.2"), None, "G1"))
    gc = gc if gc not in (None, "", "auto") else "C"
    site_info = {"seismic": seis, "ground_category": gc, "ST": ST.get(S.get("topography", "T1"), 1.0)}
    r = analyse(spec, site_info, P["project"].get("code", "NTC2018"))
    m = r["model"]
    footings = arch.footing_schedule(P, m.base_nodes)
    reactions = _reactions(r, m)
    for f in footings:
        rx = reactions[f["grid"]]
        n = max(rx.get("uls", {}).get("N_max", 0.0), rx.get("seismic", {}).get("N_max", 0.0))
        f["N_design"] = n
        f["q_design_kPa"] = round(n / (f["B"] * f["L"]), 1) if f["B"] * f["L"] else None
    checks_str = r["checks"]
    checks_geo = list(checks_site)
    geo = None
    if footings and S.get("soil"):
        cg, geo = geotech(P, r, footings)
        checks_geo += cg
        for f in footings:
            d = geo["footings"][f["grid"]]
            f["settlement_mm"], f["q_char"] = d["settlement_mm"], d["q_char"]
            f["verified"] = True
    elif footings:
        checks_geo.append(Check(
            "FOUND-BY-OTHERS", "FOUND-BY-OTHERS", "Footings sized by the user", "Foundations",
            f"{len(footings)} pad footings", "a soil profile, or the geotechnical engineer's check", "review", "major",
            "No soil profile on the site: add one in the GIS stage to verify bearing, sliding and settlement here, "
            "or send the foundation actions to the geotechnical engineer", None, "G2"))
    results = {
        "site": {"ground_category": gc, "ground": ground, "topography": S.get("topography", "T1"),
                 "ST": site_info["ST"], "spectrum": r["spectrum"]},
        "modal": r["modal"], "seismic": r["seismic"], "design": r["design"], "geotech": geo,
        "summary": {"architecture": summarise(checks_arch), "geotech": summarise(checks_geo), "structure": summarise(checks_str)},
    }
    out = {"spec": spec, "model": m, "results": results, "checks_arch": checks_arch, "checks_geo": checks_geo,
           "checks_str": checks_str, "metrics": M, "footings": footings, "reactions": reactions}
    out["report_md"] = report(P, out)
    return out


def _table(rows, head):
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    return "\n".join(lines + ["| " + " | ".join(str(x) for x in r) + " |" for r in rows])


def report(P: dict, D: dict) -> str:
    R, M = D["results"], D["metrics"]
    sa, sg, ss = R["summary"]["architecture"], R["summary"]["geotech"], R["summary"]["structure"]
    sp = R["site"]["spectrum"]
    geo = R.get("geotech")
    gr = R["site"].get("ground")
    S, A = P["site"], P["architecture"]
    src = (S.get("source") or {}).get("kind", "drawn")
    lines = [f"# {P['project']['name']} — design run", "",
             f"Code: {P['project'].get('code', 'NTC2018')}. Generated by aecpipe on fixed supports; results are for "
             "review by the engineers of record.", "",
             "## Outcome", "",
             _table([[n, x["total"], x["pass"], x["review"], x["fail"], x["governing"] or "–"]
                     for n, x in (("Architecture", sa), ("Geotechnics", sg), ("Structure", ss))],
                    ["Stage", "Checks", "Pass", "Review", "Fail", "Highest utilisation"]), "",
             "## Site and massing", "",
             f"Site from {src}" + (f", {S['address']}" if S.get("address") else "") + "."
             + (f" Plot {M['plot_m2']} m², buildable {M['buildable_m2']} m², coverage {M['coverage']:.0%}, "
                f"FAR {M['far']:.2f}." if M.get("plot_m2") else ""), "",
             _table([[M["storeys"], M["height_m"], M["footprint_m2"], M["gfa_m2"], M["net_m2"], M["bays"],
                      M["outside_grid_m2"]]],
                    ["Storeys", "Height (m)", "Footprint (m²)", "GFA (m²)", "Net (m²)", "Bays", "Outside bays (m²)"]),
             "", "## Seismic action", "",
             f"Ground category **{R['site']['ground_category']}** "
             + (f"(from the soil profile, Vs,eq {gr['vs_eq']} m/s)" if gr and gr.get("category") == R["site"]["ground_category"]
                else "(input)") + f", topography {R['site']['topography']} "
             f"(ST = {R['site']['ST']}). Spectrum {sp['code']}: S = {sp['S']:.2f}, TB = {sp['TB']:.3f} s, "
             f"TC = {sp['TC']:.3f} s, TD = {sp['TD']:.2f} s, q = {S['seismic'].get('q')}.", "",
             _table([[d, v["T1"], v["Sd_g"], v["W"], v["Fb"]] for d, v in R["seismic"].items()],
                    ["Direction", "T1 (s)", "Sd (g)", "W (kN)", "Base shear (kN)"]), "",
             f"First-mode periods on fixed supports: X {R['modal']['T1']['X']:.3f} s, Y {R['modal']['T1']['Y']:.3f} s.",
             "", "## Foundation actions and geotechnical validation", "",
             "Design actions at each column base (N compression, kN; H, M on the footing, kN and kNm). Footings are "
             "sized by the user" + (f" and verified against the soil profile with approach {geo['approach']} "
                                    "(bearing, sliding, eccentricity, settlement, angular distortion)." if geo else
                                    "; with no soil profile on the site they are not verified here: send this table "
                                    "to the geotechnical engineer."), ""]
    if S.get("soil"):
        lines += ["Soil profile (groundwater at " + f"{S['soil'].get('groundwater_depth', 0):g} m):", "",
                  _table([[l["name"], l["thickness"], l["kind"], l.get("phi", "–"), l.get("c", "–"), l.get("cu") or "–",
                           l.get("E", "–"), l.get("Vs") or "–"] for l in S["soil"]["layers"]],
                         ["Layer", "Thickness (m)", "Kind", "φ' (°)", "c' (kPa)", "cu (kPa)", "E (kPa)", "Vs (m/s)"]), ""]
    rows = []
    fmap = {f["grid"]: f for f in D["footings"]}
    for g, v in sorted(D["reactions"].items()):
        ch = v["characteristic"]
        G = ch.get("G1", {}).get("N", 0) + ch.get("G2", {}).get("N", 0)
        f = fmap.get(g)
        rows.append([g, round(G, 1), ch.get("Q", {}).get("N", 0), v.get("uls", {}).get("N_max", ""),
                     v.get("seismic", {}).get("N_min", ""), v.get("seismic", {}).get("H_max", ""),
                     v.get("seismic", {}).get("M_max", ""),
                     f"{f['B']:.2f} × {f['L']:.2f} × {f['t']:.2f} @ {f['D']:.2f}" if f else "–",
                     f["q_design_kPa"] if f else "–", f.get("settlement_mm", "–") if f else "–"])
    lines += [_table(rows, ["Base", "G (kN)", "Q (kN)", "ULS N max", "Seismic N min", "Seismic H max",
                            "Seismic M max", "Footing B × L × t @ depth (m)", "N max / area (kPa)", "Settlement (mm)"]), "",
              "## Items needing attention", ""]
    for c in D["checks_arch"] + D["checks_geo"] + D["checks_str"]:
        if c.result != "pass":
            lines.append(f"- **{c.result.upper()}** {c.element} — {c.title}: {c.measured} (required {c.required}). "
                         f"{c.clause}")
    lines += ["", "## Not covered by this run", "",
              "- Soil–structure interaction: the frame is analysed on fixed supports.",
              "- Detailed liquefaction analysis, slope stability and deep foundations, if the screening asks for them.",
              "- Cores are architectural: their walls are not modelled as shear walls.",
              "- Second-order effects in slender columns are flagged, not computed (EN 1992-1-1 §5.8.5–5.8.8).",
              "- Capacity design (strong column / weak beam, EN 1998-1 §4.4.2.3) and joint shear.",
              "- Slab design (two-way slabs) and punching."]
    return "\n".join(lines) + "\n"
