"""Settlement of shallow foundations: Boussinesq stress distribution, oedometric and consolidation
settlement, consolidation time, and the modulus of subgrade reaction for the structural springs.

References: EN 1997-1 §6.6 and Annex F (settlement evaluation), Annex H (limiting deformations).
"""
from __future__ import annotations

import math

from .soil import SoilProfile


def corner_influence(m: float, n: float) -> float:
    """Newmark influence factor under the corner of a uniformly loaded flexible rectangle
    (m = B/z, n = L/z)."""
    m2, n2 = m * m, n * n
    root = math.sqrt(m2 + n2 + 1)
    a = 2 * m * n * root / (m2 + n2 + m2 * n2 + 1) * (m2 + n2 + 2) / (m2 + n2 + 1)
    den = m2 + n2 + 1 - m2 * n2
    b = math.atan2(2 * m * n * root, den)   # atan2 keeps the correct branch when den < 0
    return (a + b) / (4 * math.pi)


def delta_sigma_center(q: float, B: float, L: float, z: float) -> float:
    """Vertical stress increase under the centre of a B x L rectangle at depth z below its base."""
    if z <= 1e-9:
        return q
    return 4 * q * corner_influence(B / 2 / z, L / 2 / z)


def footing_settlement(profile: SoilProfile, B: float, L: float, D: float, q_net: float,
                       dz: float = 0.2, z_max: float | None = None, cutoff: float = 0.2) -> dict:
    """Centre settlement of a flexible footing (conservative for rigid footings).

    Granular / layers without Cc: s = sum(dsigma * dz / Eoed).
    Layers with Cc, Cr, e0: one-dimensional consolidation with OCR.
    Integration stops where dsigma <= cutoff * sigma'v0 (EN 1997-1 Annex F.1 suggestion) or at z_max.
    """
    z_max = z_max or min(profile.depth - D, 5 * max(B, L))
    s_el = s_cons = 0.0
    rows = []
    z = dz / 2
    infl = None
    while z < z_max:
        depth = D + z
        L_ = profile.layer_at(depth)
        ds = delta_sigma_center(q_net, B, L, z)
        s0 = profile.sigma_v_eff(depth)
        if ds <= cutoff * s0 and infl is None and z > B:
            infl = z
            break
        if L_.consolidates:
            sp = s0 * max(L_.ocr, 1.0)
            sf = s0 + ds
            Cr = L_.Cr if L_.Cr is not None else L_.Cc / 6
            if sf <= sp:
                de = Cr * math.log10(sf / s0)
            else:
                de = Cr * math.log10(sp / s0) + L_.Cc * math.log10(sf / sp)
            ds_i = dz * de / (1 + L_.e0)
            s_cons += ds_i
        else:
            ds_i = ds * dz / L_.eoed()
            s_el += ds_i
        rows.append((round(depth, 2), L_.name, round(ds, 1), round(s0, 1), round(ds_i * 1000, 2)))
        z += dz
    return {"elastic": s_el, "consolidation": s_cons, "total": s_el + s_cons,
            "influence_depth": infl or z_max, "q_net": q_net, "profile_rows": rows}


def consolidation_time(cv_m2_year: float, H_dr: float, U: float = 0.9) -> float:
    """Years to reach average degree of consolidation U (Terzaghi)."""
    Up = U * 100
    Tv = math.pi / 4 * U ** 2 if Up < 60 else 1.781 - 0.933 * math.log10(100 - Up)
    return Tv * H_dr ** 2 / cv_m2_year


def subgrade_modulus(q: float, s: float) -> float:
    """ks = q / s (kN/m3) — secant value for the given load level."""
    return q / s if s > 0 else float("inf")


def g_reduction_ec8(alpha_S: float) -> float:
    """G/Gmax for the seismic strain level — EN 1998-5 Table 4.1 (alpha*S = ag*S in g)."""
    pts = [(0.0, 1.0), (0.1, 0.80), (0.2, 0.50), (0.3, 0.36)]
    if alpha_S >= 0.3:
        return 0.36
    for (a1, g1), (a2, g2) in zip(pts, pts[1:]):
        if a1 <= alpha_S <= a2:
            return g1 + (g2 - g1) * (alpha_S - a1) / (a2 - a1)
    return 1.0


def dynamic_springs(profile, B: float, L: float, D: float, alpha_S: float, depth_factor: float = 2.0) -> dict:
    """Strain-compatible footing springs for the seismic model (Gazetas 1991, surface footing,
    equivalent circle). G from Vs averaged (travel time) over depth_factor*B below the base and
    reduced with EN 1998-5 Table 4.1. Embedment is neglected (conservative, softer)."""
    zmax = D + depth_factor * max(B, L)
    t_tot = h_tot = w_tot = 0.0
    for top, Lr in zip(profile.tops, profile.layers):
        a, b = max(top, D), min(top + Lr.thickness, zmax)
        if b <= a or not Lr.Vs:
            continue
        h = b - a
        t_tot += h / Lr.Vs
        h_tot += h
        w_tot += h * (Lr.gamma_sat if a >= profile.gwt else Lr.gamma)
    if h_tot == 0:
        raise ValueError("Vs data needed below the foundation for dynamic springs")
    vs = h_tot / t_tot
    rho = (w_tot / h_tot) / 9.81
    G0 = rho * vs ** 2
    G = G0 * g_reduction_ec8(alpha_S)
    nu = profile.layer_at(D + 0.01).nu
    R = math.sqrt(B * L / math.pi)
    Rx = (B * L ** 3 / (3 * math.pi)) ** 0.25      # rocking about x (L along y)
    Ry = (L * B ** 3 / (3 * math.pi)) ** 0.25
    Rt = ((B * L * (B * B + L * L)) / (6 * math.pi)) ** 0.25
    return {"kz": 4 * G * R / (1 - nu), "kx": 8 * G * R / (2 - nu), "ky": 8 * G * R / (2 - nu),
            "krx": 8 * G * Rx ** 3 / (3 * (1 - nu)), "kry": 8 * G * Ry ** 3 / (3 * (1 - nu)),
            "krz": 16 * G * Rt ** 3 / 3, "G0": round(G0), "G": round(G), "Vs_avg": round(vs, 1)}


def footing_springs(ks: float, B: float, L: float) -> dict:
    """Equivalent springs for a footing at the column base (Winkler, rigid footing):
    Kz = ks*A, Krx = ks*B*L^3/12 (rotation about x, L along y), Kry = ks*L*B^3/12.
    Horizontal springs taken as 0.5*Kz (indicative; refine with Gazetas or PLAXIS)."""
    A = B * L
    return {"kz": ks * A, "krx": ks * B * L ** 3 / 12, "kry": ks * L * B ** 3 / 12,
            "kx": 0.5 * ks * A, "ky": 0.5 * ks * A, "krz": 1e9}
