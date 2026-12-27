"""Full structural analysis workflow: model -> modal -> seismic forces -> static cases -> combinations ->
envelopes -> EC2 design -> drift / theta -> foundation actions."""
from __future__ import annotations

from ..codes import (ACTIONS, LoadCase, ec8_spectrum_params, ntc_spectrum_params, seismic_combinations,
                     sls_combinations, uls_combinations)
from ..geotech.shallow import FootingActions
from . import design_ec2, seismic, solver
from .model import BuildingModel, generate


def _add_wind(m: BuildingModel, spec: dict):
    wind = spec.get("wind_level_forces")
    if not wind:
        return
    for d in ("X", "Y"):
        F = wind.get(d)
        if not F:
            continue
        for sign, tag in ((1, ""), (-1, "-")):
            case = f"W{d.lower()}{tag}"
            m.level_loads[case] = {k + 1: ((sign * f, 0, 0) if d == "X" else (0, sign * f, 0)) for k, f in enumerate(F)}
            m.cases.append(LoadCase(case, "Q", "wind", group="W"))


def analyse(spec: dict, site: dict, code: str = "NTC2018", springs: dict | None = None,
            model: BuildingModel | None = None, stage: str = "S4") -> dict:
    m = model or generate(spec)
    seis_spec = site.get("seismic", {})
    q = seis_spec.get("q", 3.9)
    ground = site.get("ground_category", "C")
    ST = site.get("ST", 1.0)
    if code.startswith("NTC"):
        sp = ntc_spectrum_params(seis_spec["ag_g"], seis_spec.get("F0", 2.5), seis_spec.get("Tc_star", 0.3), ground, ST)
        af = ACTIONS["NTC-A1"]
    else:
        sp = ec8_spectrum_params(seis_spec["ag_g"], ground, ST)
        af = ACTIONS["EC0-STR"]
    mf = seismic.seismic_mass_factors(m)
    md = solver.modal(m, mf, springs=springs)
    checks = []
    e_cases, info, c = seismic.lateral_forces(m, md, sp, q, stage)
    checks += c
    _add_wind(m, spec)
    results = solver.run_cases(m, [cs.name for cs in m.cases], springs)

    statics = [cs for cs in m.cases if cs.kind != "E"]
    uls = uls_combinations(statics, af)
    seis = seismic_combinations(m.cases, e_cases)
    combos = [(n, f, False) for n, f in uls] + [(n, f, True) for n, f in seis]

    conc, steel = m.concrete, m.rebar
    design = {"beams": {}, "columns": {}}
    for mem in m.members.values():
        if mem.kind == "beam":
            env = {"M_pos": -1e9, "M_neg": 1e9, "V": 0.0}
            for name, f, _ in combos:
                for e in mem.elements:
                    v = solver.combine(results, f, "ele", e)
                    for M, V in ((v[4], v[2]), (-v[10], -v[8])):
                        if M > env["M_pos"]:
                            env["M_pos"], env["combo_M_pos"] = M, name
                        if M < env["M_neg"]:
                            env["M_neg"], env["combo_M_neg"] = M, name
                        if abs(V) > abs(env["V"]):
                            env["V"], env["combo_V"] = V, name
            ch, det = design_ec2.design_beam(mem.label, env, mem.section.b, mem.section.h, mem.length, conc, steel, stage)
            checks += ch
            design["beams"][mem.label] = {**det, "M_pos": round(env["M_pos"], 1), "M_neg": round(env["M_neg"], 1),
                                          "V": round(env["V"], 1)}
        else:
            demands, nseis = [], 0.0
            e = mem.elements[0]
            for name, f, is_seis in combos:
                v = solver.combine(results, f, "ele", e)
                for N, My, Mz in ((v[0], v[4], v[5]), (-v[6], -v[10], -v[11])):
                    demands.append((name, N, My, Mz))
                    if is_seis:
                        nseis = max(nseis, N)
            ch, det = design_ec2.design_column(mem.label, demands, mem.section.b, mem.section.h, mem.length,
                                               conc, steel, seismic_N=nseis, stage=stage)
            checks += ch
            design["columns"][mem.label] = {**det, "N_max": round(max(d[1] for d in demands), 1),
                                            "N_seis": round(nseis, 1)}
    checks += seismic.drift_checks(m, results, q, stage=stage)
    checks += seismic.theta_checks(m, results, info, q, stage=stage)

    # characteristic actions on each footing (actions = - reactions)
    foot = {}
    for g in m.base_nodes:
        foot[g] = {}
        for cs in m.cases:
            r = results[cs.name]["react"][g]
            foot[g][cs.name] = FootingActions(V=r[2], Hx=-r[0], Hy=-r[1], Mx=-r[3], My=-r[4])
    return {"model": m, "modal": md, "spectrum": sp, "seismic": info, "e_cases": e_cases, "results": results,
            "combinations": [n for n, *_ in combos], "combos": combos, "checks": checks, "design": design,
            "footing_actions": foot, "q": q}
