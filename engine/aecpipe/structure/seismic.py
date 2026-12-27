"""Seismic action by the lateral force method — EN 1998-1 §4.3.3.2 / NTC 2018 §7.3.3.2 — with
accidental eccentricity (§4.3.2, 5 % of the plan dimension), plus drift and P-Delta (theta) checks."""
from __future__ import annotations

from ..checks import Check, ratio_check
from ..codes import LoadCase, design_spectrum
from .model import BuildingModel


def seismic_mass_factors(m: BuildingModel) -> dict:
    """Seismic weight G1 + G2 + sum(psi2 Q) (EN 1990 6.12b / NTC 2018 §3.2.4)."""
    f = {"G1": 1.0, "G2": 1.0}
    for c in m.cases:
        if c.kind == "Q" and c.psi[2] > 0:
            f[c.name] = c.psi[2]
    return f


def lateral_forces(m: BuildingModel, modal: dict, spectrum: dict, q: float, stage="S4"):
    """Adds cases Ex+/Ex-/Ey+/Ey- to the model and returns (e_cases, info, checks)."""
    W = m.level_weight(seismic_mass_factors(m))
    nlev = len(m.levels) - 1
    z = [m.levels[k][1] for k in range(nlev + 1)]
    x0, x1, y0, y1 = m.plan
    Lx, Ly = x1 - x0, y1 - y0
    TC = spectrum["TC"]
    info, checks = {}, []
    for d, Lperp in (("X", Ly), ("Y", Lx)):
        T1 = modal["T1"][d] or 0.075 * z[-1] ** 0.75      # EC8 (4.6) fallback
        Sd = design_spectrum(T1, spectrum, q)
        lam = 0.85 if (T1 <= 2 * TC and nlev > 2) else 1.0
        Wt = sum(W[1:])
        Fb = Sd * Wt * lam
        sz = sum(z[k] * W[k] for k in range(1, nlev + 1))
        F = [0.0] + [Fb * z[k] * W[k] / sz for k in range(1, nlev + 1)]
        info[d] = {"T1": round(T1, 3), "Sd_g": round(Sd, 4), "lambda": lam, "W": round(Wt, 1),
                   "Fb": round(Fb, 1), "F_levels": [round(f, 1) for f in F[1:]]}
        for sign, tag in ((1, "+"), (-1, "-")):
            case = f"E{d.lower()}{tag}"
            m.level_loads[case] = {
                k: ((F[k], 0.0, sign * F[k] * 0.05 * Lperp) if d == "X" else (0.0, F[k], sign * F[k] * 0.05 * Lperp))
                for k in range(1, nlev + 1)}
            if not any(c.name == case for c in m.cases):
                m.cases.append(LoadCase(case, "E"))
        lim = min(4 * TC, 2.0)
        checks.append(Check(f"LFM-{d}", "SEIS-LFM-APPLICABILITY",
                            f"Lateral force method applicable ({d}): T1 ≤ min(4TC, 2 s)", "Building",
                            f"T1 = {T1:.3f} s", f"≤ {lim:.2f} s", "pass" if T1 <= lim else "review", "major",
                            "EN 1998-1 §4.3.3.2.1(2) / NTC 2018 §7.3.3.2", round(T1 / lim, 3), stage,
                            {"note": "Regularity in elevation must also be confirmed"}))
    e_cases = {"x": ["Ex+", "Ex-"], "y": ["Ey+", "Ey-"]}
    return e_cases, info, checks


def drift_checks(m: BuildingModel, results: dict, q: float, nu: float = 0.5, limit: float = 0.005,
                 stage="S4") -> list[Check]:
    """Interstorey drift d_r = q * d_e (EN 1998-1 §4.3.4); damage limitation d_r * nu <= 0.005 h
    (§4.4.3.2(1)a, brittle non-structural elements). Uses centre-of-mass displacements."""
    out = []
    nlev = len(m.levels) - 1
    for d, case, idx in (("X", "Ex+", 0), ("Y", "Ey+", 1)):
        if case not in results:
            continue
        worst = (0.0, 1)
        prev = 0.0
        for lev in range(1, nlev + 1):
            u = results[case]["disp"][lev][idx]
            h = m.levels[lev][1] - m.levels[lev - 1][1]
            ratio = q * abs(u - prev) * nu / h
            worst = max(worst, (ratio, lev))
            prev = u
        out.append(ratio_check(f"DRIFT-{d}", "SEIS-DRIFT-DLS", f"Interstorey drift × ν ({d})",
                               f"Storey {worst[1]}", worst[0] * 1000, limit * 1000, "‰ h",
                               "EN 1998-1 §4.4.3.2(1)a / NTC 2018 §7.3.6.1", stage, nd=2))
    return out


def theta_checks(m: BuildingModel, results: dict, info: dict, q: float, stage="S4") -> list[Check]:
    """theta = P_tot d_r / (V_tot h) <= 0.10 (EN 1998-1 §4.4.2.2(2)); 0.1–0.2 allows 1/(1-theta) amplification."""
    out = []
    W = m.level_weight(seismic_mass_factors(m))
    nlev = len(m.levels) - 1
    for d, case, idx in (("X", "Ex+", 0), ("Y", "Ey+", 1)):
        if case not in results:
            continue
        F = info[d]["F_levels"]
        worst = (0.0, 1)
        for s in range(1, nlev + 1):
            P = sum(W[s:])
            V = sum(F[s - 1:])
            u1 = results[case]["disp"][s][idx]
            u0 = results[case]["disp"][s - 1][idx] if s > 1 else 0.0
            h = m.levels[s][1] - m.levels[s - 1][1]
            th = P * q * abs(u1 - u0) / (V * h) if V > 0 else 0.0
            worst = max(worst, (th, s))
        c = ratio_check(f"THETA-{d}", "SEIS-THETA", f"Second-order sensitivity θ ({d})", f"Storey {worst[1]}",
                        worst[0], 0.10, "", "EN 1998-1 §4.4.2.2(2) / NTC 2018 §7.3.1", stage, nd=3,
                        review_band=(1.0, 2.0))
        out.append(c)
    return out
