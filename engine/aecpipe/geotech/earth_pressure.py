"""Lateral earth pressure for basement / retaining walls (Rankine, Coulomb, at-rest)."""
from __future__ import annotations

import math

from ..codes import GAMMA_W
from .soil import SoilProfile


def ka_rankine(phi):
    return math.tan(math.radians(45 - phi / 2)) ** 2


def kp_rankine(phi):
    return math.tan(math.radians(45 + phi / 2)) ** 2


def k0(phi, ocr=1.0):
    """Jaky (1944) with Mayne & Kulhawy OCR correction."""
    s = math.sin(math.radians(phi))
    return (1 - s) * ocr ** s


def ka_coulomb(phi, delta=0.0, beta=0.0, alpha=90.0):
    """Coulomb active coefficient. alpha: wall back angle from horizontal (90 = vertical),
    beta: backfill slope, delta: wall friction (degrees)."""
    p, d, b, a = map(math.radians, (phi, delta, beta, alpha))
    num = math.sin(a + p) ** 2
    root = math.sqrt(math.sin(p + d) * math.sin(p - b) / (math.sin(a - d) * math.sin(a + b)))
    return num / (math.sin(a) ** 2 * math.sin(a - d) * (1 + root) ** 2)


def pressure_profile(profile: SoilProfile, H: float, state="at_rest", surcharge=0.0, dz=0.1):
    """Horizontal pressure on a wall of retained height H. Returns rows and resultant (kN/m, lever from base)."""
    rows, F, M = [], 0.0, 0.0
    n = max(1, int(round(H / dz)))
    for k in range(n + 1):
        z = H * k / n
        L = profile.layer_at(min(z + 1e-6, profile.depth - 1e-6))
        K = {"active": ka_rankine(L.phi), "passive": kp_rankine(L.phi), "at_rest": k0(L.phi, L.ocr)}[state]
        sv = profile.sigma_v_eff(z) + surcharge
        sh = K * sv - (2 * L.c * math.sqrt(K) if state == "active" else 0.0)
        sh = max(sh, 0.0)
        u = profile.u(z)
        rows.append((round(z, 2), round(K, 3), round(sh, 2), round(u, 2), round(sh + u, 2)))
    for (z1, *_, p1), (z2, *_, p2) in zip(rows, rows[1:]):
        dF = 0.5 * (p1 + p2) * (z2 - z1)
        F += dF
        M += dF * (H - 0.5 * (z1 + z2))
    return {"rows": rows, "resultant_kN_m": round(F, 1), "lever_from_base_m": round(M / F, 3) if F else 0.0}
