"""Reinforced concrete member design to EN 1992-1-1 (rectangular sections, fck <= 50 MPa).

Beams: flexure (§6.1, rectangular stress block, x/d <= 0.45 per §5.6.3), minimum/maximum steel
(§9.2.1.1), shear with variable strut angle (§6.2.2, §6.2.3), span/depth deflection control (§7.4.2).
Columns: N–M interaction by strain compatibility, biaxial bending (§5.8.9, eq. 5.39), minimum
eccentricity (§6.1(4)), slenderness screening (§5.8.3.1), seismic normalised axial load (EN 1998-1
§5.4.3.2.1(3)P, DCM nu_d <= 0.65), reinforcement ratio 1 %–4 % (EN 1998-1 §5.4.3.2.2 / NTC 2018 §7.4.6.2.2).
Units inside: N, mm, MPa. Inputs: kN, kNm, m.
"""
from __future__ import annotations

from functools import lru_cache

import math

from ..checks import Check, ratio_check

COVER_TO_CENTROID = 0.05   # m, cover + stirrup + half bar
BARS = [12, 14, 16, 18, 20, 22, 24, 26, 28, 32]
COLUMN_BAR_COUNTS = (8, 12, 16, 20)   # symmetric, intermediate bar on every face (EN 1998-1 §5.4.3.2.2(2))


def column_bars(As_mm2: float) -> tuple[str, float]:
    best = None
    for n in COLUMN_BAR_COUNTS:
        for d in BARS[1:]:
            a = n * math.pi * d * d / 4
            if a >= As_mm2 and (best is None or a < best[1] - 1e-6):
                best = (f"{n}Ø{d}", a)
    return best or (f"20Ø{BARS[-1]}", 20 * math.pi * BARS[-1] ** 2 / 4)


def bar_choice(As_mm2: float, n_min=2, n_max=8, n_pref=5) -> tuple[str, float]:
    """Smallest provided area, preferring at most n_pref bars (one layer in a 300 mm beam)."""
    best = None
    for limit in (n_pref, n_max):
        for d in BARS:
            a = math.pi * d * d / 4
            n = max(n_min, math.ceil(As_mm2 / a))
            if n > limit:
                continue
            area = n * a
            if best is None or area < best[1] - 1e-6:
                best = (f"{n}Ø{d}", area)
        if best:
            break
    if best is None:
        d = BARS[-1]
        n = math.ceil(As_mm2 / (math.pi * d * d / 4))
        best = (f"{n}Ø{d}", n * math.pi * d * d / 4)
    return best


# ------------------------------------------------------------------ beams
def beam_flexure(M_kNm, b, h, conc, steel):
    """Tension (and compression) steel for a sagging/hogging moment."""
    fcd, fck, fctm = conc.design["fcd"], conc.strengths["fck"], conc.strengths["fctm"]
    fyd, fyk = steel.design["fyd"], steel.strengths["fyk"]
    bm, d = b * 1000, (h - COVER_TO_CENTROID) * 1000
    d2 = COVER_TO_CENTROID * 1000
    M = abs(M_kNm) * 1e6
    mu = M / (bm * d * d * fcd)
    mu_lim = 0.8 * 0.45 * (1 - 0.4 * 0.45)
    As_min = max(0.26 * fctm / fyk * bm * d, 0.0013 * bm * d)
    As_max = 0.04 * bm * h * 1000
    if mu <= mu_lim:
        xi = (0.8 - math.sqrt(max(0.64 - 1.28 * mu, 0.0))) / 0.64
        z = min(d * (1 - 0.4 * xi), 0.95 * d)
        As1, As2 = M / (fyd * z), 0.0
    else:
        z = d * (1 - 0.4 * 0.45)
        Mlim = mu_lim * bm * d * d * fcd
        As2 = (M - Mlim) / (fyd * (d - d2))
        As1 = Mlim / (fyd * z) + As2
    As1 = max(As1, As_min)
    return {"As": As1, "As_comp": As2, "mu": mu, "mu_lim": mu_lim, "As_min": As_min, "As_max": As_max, "d": d}


def beam_shear(V_kN, b, h, As_tension, conc, steel, cot_max=2.5):
    fck, fcd = conc.strengths["fck"], conc.design["fcd"]
    gc = conc.design["gamma_c"]
    fywd = steel.design["fyd"]
    bm, d = b * 1000, (h - COVER_TO_CENTROID) * 1000
    V = abs(V_kN) * 1000
    k = min(1 + math.sqrt(200 / d), 2.0)
    rho = min(As_tension / (bm * d), 0.02)
    v_min = 0.035 * k ** 1.5 * math.sqrt(fck)
    VRdc = max(0.18 / gc * k * (100 * rho * fck) ** (1 / 3), v_min) * bm * d
    z = 0.9 * d
    nu1 = 0.6 * (1 - fck / 250)

    def vrdmax(cot):
        return bm * z * nu1 * fcd / (cot + 1 / cot)
    cot = cot_max
    while cot > 1.0 and vrdmax(cot) < V:
        cot -= 0.05
    cot = max(cot, 1.0)
    VRdmax = vrdmax(cot)
    rho_w_min = 0.08 * math.sqrt(fck) / steel.strengths["fyk"]
    Asw_s_min = rho_w_min * bm           # mm2/mm
    Asw_s = max(V / (z * fywd * cot), Asw_s_min) if V > VRdc else Asw_s_min
    leg = math.pi * 8 ** 2 / 4 * 2      # 2-leg Ø8
    dia = 8
    s = leg / Asw_s
    if s < 75:
        leg, dia = math.pi * 10 ** 2 / 4 * 2, 10
        s = leg / Asw_s
    s = min(math.floor(s / 25) * 25, 0.75 * d, 300)
    return {"VRdc": VRdc / 1000, "VRdmax": VRdmax / 1000, "cot_theta": round(cot, 2), "Asw_s": Asw_s,
            "stirrups": f"Ø{dia}/{int(s)} (2 legs)", "util_strut": V / VRdmax}


def span_depth_limit(rho, fck, K=1.3):
    """EN 1992-1-1 eq. (7.16a/b) with rho' = 0."""
    rho0 = math.sqrt(fck) * 1e-3
    rho = max(rho, 1e-5)
    if rho <= rho0:
        return K * (11 + 1.5 * math.sqrt(fck) * rho0 / rho + 3.2 * math.sqrt(fck) * (rho0 / rho - 1) ** 1.5)
    return K * (11 + 1.5 * math.sqrt(fck) * rho0 / rho)


def design_beam(label, env, b, h, L, conc, steel, stage="S4") -> tuple[list[Check], dict]:
    """env: {'M_pos', 'M_neg', 'V', 'combo_M_pos', 'combo_M_neg', 'combo_V'}"""
    bot = beam_flexure(max(env["M_pos"], 0.0), b, h, conc, steel)
    top = beam_flexure(abs(min(env["M_neg"], 0.0)), b, h, conc, steel)
    sh = beam_shear(env["V"], b, h, max(bot["As"], top["As"]), conc, steel)
    bars_b, Ab = bar_choice(bot["As"], n_min=2 if bot["As"] < 450 else 3)
    bars_t, At = bar_choice(top["As"], n_min=2 if top["As"] < 450 else 3)
    checks = []
    for tag, r, bars, Ap, combo in (("BOT", bot, bars_b, Ab, env.get("combo_M_pos")),
                                    ("TOP", top, bars_t, At, env.get("combo_M_neg"))):
        u = max(r["mu"] / r["mu_lim"], r["As"] / r["As_max"])
        res = "pass" if r["As"] <= r["As_max"] and r["As_comp"] == 0 else ("review" if r["As"] <= r["As_max"] else "fail")
        checks.append(Check(f"{label}-FLEX-{tag}", "EC2-BEAM-FLEXURE",
                            f"Flexure, {'sagging (bottom)' if tag == 'BOT' else 'hogging (top)'} steel", label,
                            f"As,req {r['As']:,.0f} mm² → {bars}", f"x/d ≤ 0.45, As ≤ {r['As_max']:,.0f} mm²",
                            res, "critical", "EN 1992-1-1 §6.1, §5.6.3, §9.2.1.1", round(u, 3), stage,
                            {"combination": combo, "As_comp_mm2": round(r["As_comp"]), "As_prov_mm2": round(Ap)}))
    checks.append(ratio_check(f"{label}-SHEAR", "EC2-BEAM-SHEAR", "Shear: strut capacity, stirrups " + sh["stirrups"],
                              label, abs(env["V"]), sh["VRdmax"], "kN", "EN 1992-1-1 §6.2.2, §6.2.3, §9.2.2",
                              stage, detail={"VRd_c": round(sh["VRdc"], 1), "cot_theta": sh["cot_theta"],
                                             "combination": env.get("combo_V")}))
    rho = bot["As"] / (b * 1000 * bot["d"])
    lim = span_depth_limit(rho, conc.strengths["fck"])
    ld = L / (bot["d"] / 1000)
    checks.append(ratio_check(f"{label}-DEFL", "EC2-BEAM-SPAN-DEPTH", "Deflection control by span/depth", label,
                              ld, lim, "", "EN 1992-1-1 §7.4.2 eq. (7.16), K = 1.3", stage, severity="major"))
    # EN 1998-1 §5.4.3.1.2(6) DCM critical zones: s <= min(hw/4, 24 dbw, 225, 8 dbL)
    dbl = min(int(bars_b.split("Ø")[1]), int(bars_t.split("Ø")[1]))
    dbw = int(sh["stirrups"].split("Ø")[1].split("/")[0])
    s_cz = math.floor(min(h * 1000 / 4, 24 * dbw, 225, 8 * dbl) / 25) * 25
    return checks, {"bottom": bars_b, "top": bars_t, "stirrups": sh["stirrups"],
                    "stirrups_critical_zone": f"Ø{dbw}/{s_cz} over {max(h, 0.0):.2f} m from supports (EC8 DCM)",
                    "As_bot": round(bot["As"]), "As_top": round(top["As"])}


# ------------------------------------------------------------------ columns
def nm_curve(b, h, As_tot, conc, steel, n=60):
    """Uniaxial N–M interaction (depth h in the bending direction), bars on the perimeter
    modelled as three layers 37.5 % / 25 % / 37.5 %. Returns list of (N kN, M kNm), N compression +.
    Cached: every load combination of a column asks for the same curve."""
    return _nm_curve(round(b, 4), round(h, 4), round(As_tot, 2), conc.design["fcd"], steel.design["fyd"], n)


@lru_cache(maxsize=4096)
def _nm_curve(b, h, As_tot, fcd, fyd, n):
    Es = 200000.0
    ecu = 0.0035
    bm, hm = b * 1000, h * 1000
    dp = COVER_TO_CENTROID * 1000
    layers = [(0.375 * As_tot, dp), (0.25 * As_tot, hm / 2), (0.375 * As_tot, hm - dp)]
    pts = []
    for k in range(n):
        x = hm * (0.02 * (1.12 ** k))
        a = min(0.8 * x, hm)
        Nc = fcd * bm * a
        N, M = Nc, Nc * (hm / 2 - a / 2)
        for As, di in layers:
            eps = ecu * (x - di) / x
            sig = max(-fyd, min(fyd, Es * eps))
            N += As * sig
            M += As * sig * (hm / 2 - di)
        pts.append((N / 1000, M / 1e6))
        if a >= hm and x > 3 * hm:
            break
    N0 = (fcd * bm * hm + As_tot * min(fyd, 0.002 * Es)) / 1000
    pts.append((N0, 0.0))
    pts.sort()
    return pts, N0


def mrd_at(pts, N):
    """M_Rd for axial load N (interpolated on the compression branch)."""
    best = 0.0
    for (n1, m1), (n2, m2) in zip(pts, pts[1:]):
        if n1 <= N <= n2 and n2 > n1:
            m = m1 + (m2 - m1) * (N - n1) / (n2 - n1)
            best = max(best, m)
    return best


def biaxial_util(N, Mx, My, b, h, As, conc, steel):
    """EN 1992-1-1 eq. (5.39). Mx: bending with depth h (about the b-axis), My: depth b."""
    ph, N0 = nm_curve(b, h, As, conc, steel)
    pb, _ = nm_curve(h, b, As, conc, steel)
    if N >= N0:
        return 99.0, N0
    Mrx, Mry = mrd_at(ph, N), mrd_at(pb, N)
    if Mrx <= 0 or Mry <= 0:
        return 99.0, N0
    r = N / N0
    a = 1.0 if r <= 0.1 else (2.0 if r >= 1.0 else (1.0 + (r - 0.1) / 0.6 * 0.5 if r <= 0.7 else 1.5 + (r - 0.7) / 0.3 * 0.5))
    return (abs(Mx) / Mrx) ** a + (abs(My) / Mry) ** a, N0


def design_column(label, demands, b, h, L, conc, steel, seismic_N=None, stage="S4") -> tuple[list[Check], dict]:
    """demands: list of (combo, N, M_about_y (depth b), M_about_z (depth h)) — N compression +."""
    Ac = b * h * 1e6
    fcd = conc.design["fcd"]
    checks = []
    e0b, e0h = max(b / 30, 0.02), max(h / 30, 0.02)
    chosen = None
    for rho in [0.01 + 0.0025 * k for k in range(13)]:
        As = rho * Ac
        worst = (0.0, None)
        for combo, N, My, Mz in demands:
            Nc = max(N, 0.0)
            Mb = max(abs(My), Nc * e0b)     # depth b
            Mh = max(abs(Mz), Nc * e0h)     # depth h
            u, N0 = biaxial_util(Nc, Mh, Mb, b, h, As, conc, steel)
            if u > worst[0]:
                worst = (u, combo, N, My, Mz)
        if worst[0] <= 1.0:
            chosen = (rho, As, worst)
            break
    if chosen is None:
        chosen = (0.04, 0.04 * Ac, worst)
    rho, As, worst = chosen
    bars, Ap = column_bars(As)
    u = worst[0]
    checks.append(Check(f"{label}-NM", "EC2-COLUMN-NM-BIAXIAL", f"Biaxial N–M capacity, ρ = {rho*100:.2f} % ({bars})",
                        label, f"util {u:.2f}" if u < 90 else "N > NRd", "≤ 1.00 with ρ ≤ 4 %",
                        "pass" if u <= 1.0 else "fail", "critical", "EN 1992-1-1 §5.8.9 eq. (5.39), §6.1(4)",
                        round(min(u, 99), 3), stage,
                        {"combination": worst[1], "N": round(worst[2] or 0, 1), "As_req_mm2": round(As)}))
    if seismic_N is not None:
        nud = seismic_N * 1000 / (Ac * fcd)
        checks.append(ratio_check(f"{label}-NUD", "EC8-COLUMN-AXIAL", "Normalised axial load νd (seismic)", label,
                                  nud, 0.65, "", "EN 1998-1 §5.4.3.2.1(3)P (DCM)", stage, nd=3))
    Nmax = max(d[1] for d in demands)
    n_rel = max(Nmax * 1000 / (Ac * fcd), 0.05)
    lam = L / (min(b, h) / math.sqrt(12))
    lam_lim = 20 * 0.7 * 1.1 * 0.7 / math.sqrt(n_rel)
    checks.append(Check(f"{label}-SLEND", "EC2-COLUMN-SLENDERNESS", "Slenderness (l0 = storey height)", label,
                        f"λ = {lam:.1f}", f"≤ λlim = {lam_lim:.1f}", "pass" if lam <= lam_lim else "review", "major",
                        "EN 1992-1-1 §5.8.3.1 — if exceeded include 2nd-order effects (§5.8.5–5.8.8)",
                        round(lam / lam_lim, 3), stage))
    return checks, {"rho": round(rho, 4), "As_mm2": round(As), "bars": bars}
