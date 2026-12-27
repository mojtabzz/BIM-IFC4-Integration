"""Site-level geotechnical checks: ground category, topography, liquefaction screening, uplift."""
from __future__ import annotations

from ..checks import Check, ratio_check
from ..codes import GAMMA_W, ground_category_from_vs, topography_factor
from .soil import SoilProfile


def ground_category(profile: SoilProfile, D: float) -> dict:
    vs = profile.vs_profile(D)
    if not vs:
        return {"category": None, "vs_eq": None, "note": "No Vs data — category must be set manually"}
    cat, vs_eq = ground_category_from_vs(vs)
    return {"category": cat, "vs_eq": round(vs_eq, 1), "clause": "NTC 2018 §3.2.2 / EN 1998-1 §3.1.2"}


def liquefaction_screening(profile: SoilProfile, ag_g: float, Mw: float | None = None, stage="S2") -> Check:
    """NTC 2018 §7.11.3.4.2 exclusion criteria (any one sufficient):
    1) ag < 0.1 g; 2) groundwater deeper than 15 m; 3) clean sands with (N1)60 > 30;
    4) grain size outside the susceptible range (fines >= 35 % assumed non-susceptible here).
    If none applies a detailed analysis is required."""
    reasons = []
    if ag_g < 0.1:
        reasons.append(f"ag = {ag_g:.3f} g < 0.10 g")
    if profile.gwt > 15:
        reasons.append(f"groundwater at {profile.gwt:.1f} m > 15 m")
    susceptible = []
    for top, L in zip(profile.tops, profile.layers):
        if top > 20 or L.kind != "granular" or top + L.thickness <= profile.gwt:
            continue
        if L.N60 is not None and L.N60 > 30:
            continue
        if L.fines is not None and L.fines >= 35:
            continue
        susceptible.append(L.name)
    if not susceptible:
        reasons.append("no saturated loose granular layer in the top 20 m")
    ok = bool(reasons)
    return Check("SITE-LIQ", "GEO-LIQUEFACTION-SCREEN", "Liquefaction exclusion criteria", "Site",
                 "; ".join(reasons) if ok else "Susceptible: " + ", ".join(susceptible),
                 "One exclusion criterion met", "pass" if ok else "review", "critical",
                 "NTC 2018 §7.11.3.4.2; EN 1998-5 §4.1.4", None, stage)


def uplift_check(depth_base: float, gwt: float, area: float, G_stab_k: float, code="EC7", stage="S2",
                 label="Basement") -> Check:
    """UPL: G_dst,d + Q_dst,d <= G_stb,d + R_d (R_d neglected).
    EC7 Table A.15: gamma_G,dst 1.0, gamma_G,stb 0.9. NTC 2018 Tab. 6.2.III: 1.1 / 0.9."""
    hw = max(0.0, depth_base - gwt)
    U = GAMMA_W * hw * area
    g_dst, g_stb = (1.1, 0.9) if code.startswith("NTC") else (1.0, 0.9)
    return ratio_check(f"{label}-UPL", "GEO-UPLIFT", "Hydraulic uplift (UPL)", label, g_dst * U, g_stb * G_stab_k,
                       "kN", "EN 1997-1 §2.4.7.4, Table A.15 / NTC 2018 §6.2.4.2", stage)


def topography(slope_deg: float, ridge=False) -> dict:
    cat, st = topography_factor(slope_deg, ridge)
    return {"category": cat, "ST": st, "slope_deg": slope_deg, "clause": "NTC 2018 §3.2.2, Tab. 3.2.III/V"}
