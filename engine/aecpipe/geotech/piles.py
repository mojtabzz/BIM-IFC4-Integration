"""Single pile axial compression resistance from ground parameters (preliminary design).

Shaft: alpha method in clay (API RP 2GEO alpha = f(cu/sigma'v)), beta method in sand
(tau = K tan(delta) sigma'v). Base: 9 cu in clay, Nq sigma'v in sand with a limiting value.
Design resistance: EN 1997-1 §7.6.2.3 / NTC 2018 §6.4.3.1.1 with correlation factors xi3/xi4.
These are PRELIMINARY values to size piles before PLAXIS / load tests.
"""
from __future__ import annotations

import math

from ..codes import PILE_R, xi_factors
from .soil import SoilProfile

DEFAULTS = {
    "bored": {"K": 0.7, "delta_ratio": 1.0, "tau_max": 120.0, "qb_max": 4000.0},
    "driven": {"K": 1.0, "delta_ratio": 0.8, "tau_max": 150.0, "qb_max": 10000.0},
}


def alpha_api(cu, sv_eff):
    psi = cu / max(sv_eff, 1e-6)
    a = 0.5 * psi ** -0.5 if psi <= 1 else 0.5 * psi ** -0.25
    return min(a, 1.0)


def pile_resistance(profile: SoilProfile, diameter: float, length: float, head_depth: float = 0.0,
                    pile_type: str = "bored", dz: float = 0.25) -> dict:
    p = DEFAULTS[pile_type]
    per = math.pi * diameter
    Rs, rows = 0.0, []
    z = head_depth + dz / 2
    toe = head_depth + length
    while z < toe:
        L = profile.layer_at(z)
        sv = profile.sigma_v_eff(z)
        if L.cu:
            tau = alpha_api(L.cu, sv) * L.cu
        else:
            tau = p["K"] * math.tan(math.radians(p["delta_ratio"] * L.phi)) * sv
        tau = min(tau, p["tau_max"])
        Rs += tau * per * dz
        rows.append((round(z, 2), L.name, round(tau, 1)))
        z += dz
    Lt = profile.layer_at(toe)
    svt = profile.sigma_v_eff(toe)
    if Lt.cu:
        qb = 9 * Lt.cu
    else:
        phi = math.radians(Lt.phi)
        Nq = math.exp(math.pi * math.tan(phi)) * math.tan(math.pi / 4 + phi / 2) ** 2
        qb = min(Nq * svt, p["qb_max"])
    Rb = qb * math.pi * diameter ** 2 / 4
    return {"Rs": Rs, "Rb": Rb, "Rc": Rs + Rb, "qb": qb, "toe_layer": Lt.name, "shaft_rows": rows}


def pile_design_resistance(r: dict, code: str, pile_type: str = "bored", n_profiles: int = 1) -> dict:
    """Rc;d from calculated resistances via correlation factors (one calculation per profile)."""
    xi3, xi4 = xi_factors(n_profiles, code)
    xi = max(xi3, xi4) if n_profiles == 1 else xi3     # single profile: mean = min
    gb, gs, gt = PILE_R[code][pile_type]
    Rbk, Rsk = r["Rb"] / xi, r["Rs"] / xi
    return {"xi": xi, "Rbk": Rbk, "Rsk": Rsk, "Rcd": Rbk / gb + Rsk / gs, "gamma": (gb, gs, gt)}


def piles_required(Fcd: float, profile: SoilProfile, code: str, diameter=0.6, length=15.0, head_depth=1.5,
                   pile_type="bored", group_efficiency=1.0) -> dict:
    r = pile_resistance(profile, diameter, length, head_depth, pile_type)
    d = pile_design_resistance(r, code, pile_type)
    n = max(1, math.ceil(Fcd / (d["Rcd"] * group_efficiency)))
    return {"n_piles": n, "diameter": diameter, "length": length, "Rcd_single": round(d["Rcd"], 1),
            "Rs_cal": round(r["Rs"], 1), "Rb_cal": round(r["Rb"], 1), "xi": d["xi"], "toe_layer": r["toe_layer"]}
