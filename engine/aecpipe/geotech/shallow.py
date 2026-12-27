"""Shallow foundation verification and sizing to EN 1997-1 / NTC 2018 (or ASD).

ULS: bearing (EN 1997-1 §6.5.2, Annex D), sliding (§6.5.3), large eccentricity (§6.5.4).
SLS: settlement (§6.6, Annex F) against a project limit; no-uplift under quasi-permanent loads.
Seismic combinations are checked with the same resistance factors (NTC 2018 §7.11.5.3.1).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from ..checks import Check, ratio_check
from ..codes import (ACTIONS, GEO_APPROACHES, GEO_SETS, LoadCase, seismic_combinations,
                     sls_combinations, uls_combinations)
from . import bearing
from .settlement import footing_settlement, footing_springs, subgrade_modulus
from .soil import SoilProfile

CONCRETE_UW = 25.0


@dataclass
class FootingActions:
    """Characteristic actions at the column base (top of pedestal at ground level).
    B is along global X, L along global Y. My causes eccentricity along B, Mx along L."""
    V: float = 0.0
    Hx: float = 0.0
    Hy: float = 0.0
    Mx: float = 0.0
    My: float = 0.0

    def scaled(self, f):
        return FootingActions(self.V * f, self.Hx * f, self.Hy * f, self.Mx * f, self.My * f)

    def __add__(self, o):
        return FootingActions(self.V + o.V, self.Hx + o.Hx, self.Hy + o.Hy, self.Mx + o.Mx, self.My + o.My)


@dataclass
class Footing:
    B: float
    L: float
    D: float          # depth of the base below ground level
    t: float = 0.6    # thickness
    label: str = "F"

    @property
    def area(self):
        return self.B * self.L

    def self_weight(self, gamma_fill=18.0):
        return self.area * (self.t * CONCRETE_UW + max(0.0, self.D - self.t) * gamma_fill)


def combine(cases: dict, factors: dict) -> FootingActions:
    out = FootingActions()
    for name, f in factors.items():
        if name in cases and f:
            out = out + cases[name].scaled(f)
    return out


def _favourable_vertical(cases, defs, factors, af, seismic):
    """Vertical load for sliding: permanent actions with favourable factors, variable actions omitted
    (seismic combinations keep their own factors)."""
    if seismic:
        return combine(cases, factors).V
    kinds = {d.name: d.kind for d in defs}
    V = 0.0
    for name, f in factors.items():
        k = kinds.get(name)
        if k == "G1":
            V += cases[name].V * af.gG1_fav
        elif k == "G2":
            V += cases[name].V * af.gG2_fav
    return V


def _theta(B, L, eB, eL, Hx, Hy):
    bx, ly = B - 2 * eB, L - 2 * eL
    if bx <= ly:   # B' along x, L' along y
        return math.degrees(math.atan2(abs(Hx), abs(Hy) + 1e-12))
    return math.degrees(math.atan2(abs(Hy), abs(Hx) + 1e-12))


def verify_footing(fo: Footing, profile: SoilProfile, cases: dict, defs: list[LoadCase],
                   e_cases: dict | None, approach: str, s_lim: float = 0.025, stage: str = "S2",
                   gamma_fill: float = 18.0) -> tuple[list[Check], dict]:
    cases = dict(cases)
    cases["W_found"] = FootingActions(V=fo.self_weight(gamma_fill))
    defs = list(defs) + [LoadCase("W_found", "G1")]
    B, L, D = fo.B, fo.L, fo.D
    soil = profile.layer_at(D + 1e-3)
    u_base = profile.u(D)
    q_eff = profile.sigma_v_eff(D)
    q_tot = profile.sigma_v(D)
    checks: list[Check] = []
    gov = {}
    el = fo.label

    for set_key in GEO_APPROACHES[approach]:
        gs = GEO_SETS[set_key]
        af = ACTIONS[gs.actions]
        combos = [(n, f, False) for n, f in uls_combinations([d for d in defs if d.kind != "E"], af, set_key)]
        if e_cases:
            combos += [(n, f, True) for n, f in seismic_combinations(defs, e_cases)]
        worst = {"bearing": None, "sliding": None, "ecc": None}
        for name, f, seis in combos:
            a = combine(cases, f)
            Mx_b = a.Mx - a.Hy * D
            My_b = a.My + a.Hx * D
            V_eff = a.V - u_base * fo.area
            if V_eff <= 0:
                worst["ecc"] = max(worst["ecc"] or (0, ""), (99.0, name))
                continue
            eB, eL = abs(My_b) / V_eff, abs(Mx_b) / V_eff
            Bp, Lp = bearing.effective_dims(B, L, eB, eL)
            H = math.hypot(a.Hx, a.Hy)
            th = _theta(B, L, eB, eL, a.Hx, a.Hy)
            # --- bearing, drained (long term)
            phi_d = math.degrees(math.atan(math.tan(math.radians(soil.phi)) / gs.g_phi))
            c_d = soil.c / gs.g_c
            g_eff = profile.gamma_eff_below(D, max(Bp, 0.1))
            r = bearing.drained(Bp, Lp, phi_d, c_d, g_eff, q_eff, V_eff, H, th)
            fs = gs.global_fs_bearing or gs.gR_v
            Rd = r["R"] / fs
            u_b = V_eff / Rd if Rd > 0 else 99.0
            mode = "drained"
            # --- bearing, undrained (short term) for cohesive soil
            if soil.cu:
                ru = bearing.undrained(Bp, Lp, soil.cu / gs.g_cu, q_tot, H)
                Rdu = ru["R"] / fs
                uu = a.V / Rdu if Rdu > 0 else 99.0
                if uu > u_b:
                    u_b, Rd, r, mode = uu, Rdu, ru, "undrained"
            cand = (u_b, name, Rd, V_eff if mode == "drained" else a.V, r, mode, eB, eL)
            if worst["bearing"] is None or cand[0] > worst["bearing"][0]:
                worst["bearing"] = cand
            # --- sliding
            if H > 1e-6:
                Vf = _favourable_vertical(cases, defs, f, af, seis) - u_base * fo.area
                Rh = max(0.0, Vf) * math.tan(math.radians(phi_d))   # delta = phi' for cast-in-place
                if soil.cu:
                    Rh = min(Rh, Bp * Lp * soil.cu / gs.g_cu) if Bp > 0 else 0.0
                Rhd = Rh / (gs.global_fs_sliding or gs.gR_h)
                us = H / Rhd if Rhd > 0 else 99.0
                if worst["sliding"] is None or us > worst["sliding"][0]:
                    worst["sliding"] = (us, name, Rhd, H)
            # --- large eccentricity
            ue = max(eB / (B / 3), eL / (L / 3))
            if worst["ecc"] is None or ue > worst["ecc"][0]:
                worst["ecc"] = (ue, name, eB, eL)

        sfx = gs.key
        if worst["bearing"]:
            u_b, cname, Rd, Vd, r, mode, eB, eL = worst["bearing"]
            checks.append(ratio_check(
                f"{el}-BRG-{sfx}", "GEO-BEARING", f"Bearing resistance ({mode}, {gs.label})", el,
                Vd, Rd, "kN", f"{gs.clause}; EN 1997-1 §6.5.2.2, Annex D", stage,
                detail={"combination": cname, "B_eff": round(r.get("B_eff", 0), 3),
                        "L_eff": round(r.get("L_eff", 0), 3), "q_ult": round(r.get("q_ult", 0), 1),
                        "factors_N": r.get("N"), "eB": round(eB, 3), "eL": round(eL, 3)}))
            gov[f"bearing_{sfx}"] = {"util": round(u_b, 3), "combination": cname}
        if worst["sliding"]:
            us, cname, Rhd, H = worst["sliding"]
            checks.append(ratio_check(f"{el}-SLD-{sfx}", "GEO-SLIDING", f"Sliding resistance ({gs.label})", el,
                                      H, Rhd, "kN", f"{gs.clause}; EN 1997-1 §6.5.3", stage,
                                      detail={"combination": cname}))
        if worst["ecc"]:
            ue, cname, *e = worst["ecc"]
            if ue >= 99:
                checks.append(Check(f"{el}-ECC-{sfx}", "GEO-ECCENTRICITY", "Net uplift of footing", el,
                                    "V' ≤ 0", "V' > 0", "fail", "critical", "EN 1997-1 §6.5.4", 99, stage))
            else:
                eB, eL = e
                checks.append(Check(
                    f"{el}-ECC-{sfx}", "GEO-ECCENTRICITY", f"Load eccentricity within B/3 ({gs.label})", el,
                    f"e/B = {max(eB / B, eL / L):.3f}", "≤ 0.333", "pass" if ue <= 1 else "fail", "critical",
                    "EN 1997-1 §6.5.4(1)P", round(ue, 3), stage, {"combination": cname}))

    # ---- SLS: settlement under characteristic loads, no uplift under quasi-permanent
    char = sls_combinations([d for d in defs if d.kind != "E"], "characteristic")
    Vk = max(combine(cases, f).V for _, f in char)
    q = Vk / fo.area
    q_net = max(0.0, q - q_tot)
    st = footing_settlement(profile, B, L, D, q_net)
    s = st["total"]
    checks.append(ratio_check(f"{el}-SET", "GEO-SETTLEMENT", "Total settlement (centre, characteristic SLS)", el,
                              s * 1000, s_lim * 1000, "mm", "EN 1997-1 §6.6, Annex F; limit per Annex H / project",
                              stage, severity="major",
                              detail={"elastic_mm": round(st["elastic"] * 1000, 1),
                                      "consolidation_mm": round(st["consolidation"] * 1000, 1),
                                      "q_net": round(q_net, 1), "influence_depth": round(st["influence_depth"], 2)}))
    qp = sls_combinations([d for d in defs if d.kind != "E"], "quasi-permanent")[0][1]
    a = combine(cases, qp)
    V_eff = a.V - u_base * fo.area
    e_qp = max(abs(a.My + a.Hx * D) / (B / 6), abs(a.Mx - a.Hy * D) / (L / 6)) / max(V_eff, 1e-6)
    checks.append(Check(f"{el}-NOUPLIFT", "GEO-NO-UPLIFT-QP", "Resultant in middle third (quasi-permanent)", el,
                        f"e/(B/6) = {e_qp:.2f}", "≤ 1.00", "pass" if e_qp <= 1 else "review", "minor",
                        "EN 1997-1 §6.5.4 (good practice)", round(e_qp, 3), stage))

    # ---- weaker layer within 2B below the base -> needs PLAXIS / two-layer check
    weak = [Lr for top, Lr in zip(profile.tops, profile.layers)
            if D < top < D + 2 * B and (Lr.phi < soil.phi - 3 or (Lr.cu and not soil.cu))]
    if weak:
        checks.append(Check(f"{el}-WEAK", "GEO-WEAK-LAYER", "Weaker layer within 2B below base", el,
                            ", ".join(w.name for w in weak), "Punching / two-layer check",
                            "review", "major", "EN 1997-1 §6.5.2.2(2) — verify in PLAXIS", None, stage))

    ks = subgrade_modulus(q_net, s) if s > 0 else 1e6
    return checks, {"footing": fo.__dict__, "Vk_max": round(Vk, 1), "q_char": round(q, 1),
                    "settlement": {k: (round(v, 4) if isinstance(v, float) else v)
                                   for k, v in st.items() if k != "profile_rows"},
                    "ks_kN_m3": round(ks), "springs": footing_springs(ks, B, L), "governing": gov}


def design_footing(profile: SoilProfile, cases: dict, defs: list[LoadCase], e_cases: dict | None,
                   approach: str, D: float, col_b: float, s_lim=0.025, label="F", B_max=5.0, step=0.1,
                   stage="S2"):
    """Smallest square footing that passes every ULS/SLS check (reviews allowed)."""
    B = max(1.0, col_b + 0.4)
    last = None
    while B <= B_max + 1e-9:
        t = max(0.5, math.ceil((B - col_b) / 4 / 0.05) * 0.05)   # rigid: overhang <= 2 t
        fo = Footing(round(B, 2), round(B, 2), D, t, label)
        chk, det = verify_footing(fo, profile, cases, defs, e_cases, approach, s_lim, stage)
        last = (fo, chk, det)
        if all(c.result != "fail" for c in chk):
            det["status"] = "ok"
            return last
        B += step
    fo, chk, det = last
    det["status"] = "exceeds B_max"
    chk.append(Check(f"{label}-SIZE", "GEO-FOOTING-SIZE", "Isolated footing size", label,
                     f"> {B_max:.1f} m", f"≤ {B_max:.1f} m", "fail", "major",
                     "Design decision: consider combined footing, raft or piles", None, stage))
    return fo, chk, det
