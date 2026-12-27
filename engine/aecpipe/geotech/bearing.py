"""Bearing resistance of shallow foundations — EN 1997-1 Annex D (sample analytical method).

Drained  (D.4): R/A' = c'Nc bc sc ic + q' Nq bq sq iq + 0.5 gamma' B' Ngamma bgamma sgamma igamma
Undrained (D.3): R/A' = (pi+2) cu bc sc ic + q
Base inclination alpha = 0 (horizontal base), so b-factors are 1.
"""
from __future__ import annotations

import math


def factors(phi_deg: float) -> tuple[float, float, float]:
    phi = math.radians(phi_deg)
    if phi_deg < 1e-6:
        return 2 + math.pi, 1.0, 0.0
    Nq = math.exp(math.pi * math.tan(phi)) * math.tan(math.pi / 4 + phi / 2) ** 2
    Nc = (Nq - 1) / math.tan(phi)
    Ng = 2 * (Nq - 1) * math.tan(phi)     # rough base, delta >= phi'/2
    return Nc, Nq, Ng


def effective_dims(B: float, L: float, eB: float, eL: float) -> tuple[float, float]:
    """B' = B - 2 eB, L' = L - 2 eL (EN 1997-1 Annex D.1). Returned with B' <= L'."""
    Bp, Lp = B - 2 * abs(eB), L - 2 * abs(eL)
    if Bp <= 0 or Lp <= 0:
        return 0.0, 0.0
    return (Bp, Lp) if Bp <= Lp else (Lp, Bp)


def drained(Bp, Lp, phi_d, c_d, gamma_eff, q_eff, V, H=0.0, theta_deg=90.0) -> dict:
    """theta: angle between H and the L' direction (90° = H acts along B')."""
    if Bp <= 0:
        return {"R": 0.0, "q_ult": 0.0}
    Nc, Nq, Ng = factors(phi_d)
    phi = math.radians(phi_d)
    r = Bp / Lp
    sq = 1 + r * math.sin(phi)
    sg = 1 - 0.3 * r
    sc = (sq * Nq - 1) / (Nq - 1) if Nq > 1 else 1 + 0.2 * r
    A = Bp * Lp
    if H > 0:
        mB = (2 + r) / (1 + r)
        mL = (2 + 1 / r) / (1 + 1 / r)
        th = math.radians(theta_deg)
        m = mL * math.cos(th) ** 2 + mB * math.sin(th) ** 2
        denom = V + A * c_d / math.tan(phi) if phi > 0 else V
        x = max(0.0, 1 - H / denom)
        iq, ig = x ** m, x ** (m + 1)
        ic = iq - (1 - iq) / (Nc * math.tan(phi)) if phi > 0 else iq
    else:
        iq = ig = ic = 1.0
    qu = c_d * Nc * sc * ic + q_eff * Nq * sq * iq + 0.5 * gamma_eff * Bp * Ng * sg * ig
    return {"R": qu * A, "q_ult": qu, "A_eff": A, "B_eff": Bp, "L_eff": Lp,
            "N": (round(Nc, 2), round(Nq, 2), round(Ng, 2)), "s": (round(sc, 3), round(sq, 3), round(sg, 3)),
            "i": (round(ic, 3), round(iq, 3), round(ig, 3))}


def undrained(Bp, Lp, cu_d, q_total, H=0.0) -> dict:
    if Bp <= 0:
        return {"R": 0.0, "q_ult": 0.0}
    A = Bp * Lp
    sc = 1 + 0.2 * Bp / Lp
    ic = 0.5 * (1 + math.sqrt(max(0.0, 1 - H / (A * cu_d)))) if H > 0 else 1.0
    if H >= A * cu_d:
        ic = 0.0
    qu = (math.pi + 2) * cu_d * sc * ic + q_total
    return {"R": qu * A, "q_ult": qu, "A_eff": A, "B_eff": Bp, "L_eff": Lp, "s": (round(sc, 3),),
            "i": (round(ic, 3),)}
