"""Code parameters shared by every module.

* EN 1990 / NTC 2018 load combinations (ULS fundamental, SLS, seismic)
* EN 1997-1 / NTC 2018 partial factor sets for geotechnical verifications
* EN 1998-1 / NTC 2018 seismic response spectra and ground/topography factors

Units: kN, m, kPa unless stated. Spectral accelerations in g.
"""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass

GAMMA_W = 9.81  # kN/m3

# ---------------------------------------------------------------- psi factors
# EN 1990 Table A1.1 = NTC 2018 Tab. 2.5.I   (psi0, psi1, psi2)
PSI = {
    "A": (0.7, 0.5, 0.3),      # residential
    "B": (0.7, 0.5, 0.3),      # offices
    "C": (0.7, 0.7, 0.6),      # assembly
    "D": (0.7, 0.7, 0.6),      # shopping
    "E": (1.0, 0.9, 0.8),      # storage
    "H": (0.0, 0.0, 0.0),      # roofs (maintenance only)
    "snow": (0.5, 0.2, 0.0),   # sites below 1000 m a.s.l.
    "snow_high": (0.7, 0.5, 0.2),
    "wind": (0.6, 0.2, 0.0),
}


@dataclass(frozen=True)
class LoadCase:
    """A characteristic load case. kind: G1 structural permanent, G2 non-structural
    permanent, Q variable (psi_key selects psi factors), E seismic."""
    name: str
    kind: str
    psi_key: str = "A"
    group: str | None = None   # mutually exclusive alternatives (e.g. wind directions)

    @property
    def psi(self):
        return PSI[self.psi_key]


# ------------------------------------------------------------ factor sets
@dataclass(frozen=True)
class ActionFactors:
    """Partial factors on actions (unfavourable / favourable)."""
    name: str
    gG1: float
    gG1_fav: float
    gG2: float
    gG2_fav: float
    gQ: float
    clause: str


ACTIONS = {
    "EC0-STR": ActionFactors("EN 1990 STR (6.10)", 1.35, 1.0, 1.35, 1.0, 1.5,
                             "EN 1990 §6.4.3.2 eq. (6.10), Table A1.2(B)"),
    "NTC-A1": ActionFactors("NTC 2018 A1 (STR)", 1.3, 1.0, 1.5, 0.8, 1.5,
                            "NTC 2018 §2.5.3, Tab. 2.6.I"),
    "EC7-A1": ActionFactors("EC7 A1", 1.35, 1.0, 1.35, 1.0, 1.5, "EN 1997-1 Table A.3"),
    "EC7-A2": ActionFactors("EC7 A2", 1.0, 1.0, 1.0, 1.0, 1.3, "EN 1997-1 Table A.3"),
    "UNFACTORED": ActionFactors("Unfactored (ASD / SLS)", 1.0, 1.0, 1.0, 1.0, 1.0, "—"),
}


@dataclass(frozen=True)
class GeoSet:
    """A complete geotechnical verification set: actions + soil (M) + resistance (R)."""
    key: str
    label: str
    actions: str          # key in ACTIONS
    g_phi: float          # applied to tan(phi')
    g_c: float            # effective cohesion
    g_cu: float           # undrained strength
    gR_v: float           # bearing resistance
    gR_h: float           # sliding resistance
    clause: str
    global_fs_bearing: float | None = None   # ASD only
    global_fs_sliding: float | None = None


GEO_SETS = {
    "EC7-DA1-C1": GeoSet("EC7-DA1-C1", "EC7 DA1 C1 (A1+M1+R1)", "EC7-A1", 1.0, 1.0, 1.0, 1.0, 1.0,
                         "EN 1997-1 §2.4.7.3.4.2, Tables A.3–A.5"),
    "EC7-DA1-C2": GeoSet("EC7-DA1-C2", "EC7 DA1 C2 (A2+M2+R1)", "EC7-A2", 1.25, 1.25, 1.4, 1.0, 1.0,
                         "EN 1997-1 §2.4.7.3.4.2, Tables A.3–A.5"),
    "EC7-DA2": GeoSet("EC7-DA2", "EC7 DA2 (A1+M1+R2)", "EC7-A1", 1.0, 1.0, 1.0, 1.4, 1.1,
                      "EN 1997-1 §2.4.7.3.4.3, Tables A.3–A.5"),
    # DA3: structural actions (from the superstructure) use A1, soil M2, resistance R3
    "EC7-DA3": GeoSet("EC7-DA3", "EC7 DA3 (A1*+M2+R3)", "EC7-A1", 1.25, 1.25, 1.4, 1.0, 1.0,
                      "EN 1997-1 §2.4.7.3.4.4, Tables A.3–A.5"),
    "NTC2018": GeoSet("NTC2018", "NTC 2018 Approccio 2 (A1+M1+R3)", "NTC-A1", 1.0, 1.0, 1.0, 2.3, 1.1,
                      "NTC 2018 §6.4.2.1, Tab. 6.2.I, 6.2.II, 6.4.I"),
    "ASD": GeoSet("ASD", "Allowable stress (global FS)", "UNFACTORED", 1.0, 1.0, 1.0, 1.0, 1.0,
                  "IBC 2021 §1806 / common practice FS 3.0 bearing, 1.5 sliding",
                  global_fs_bearing=3.0, global_fs_sliding=1.5),
}

# Design approaches that require several sets to be checked
GEO_APPROACHES = {
    "EC7-DA1": ["EC7-DA1-C1", "EC7-DA1-C2"],
    "EC7-DA2": ["EC7-DA2"],
    "EC7-DA3": ["EC7-DA3"],
    "NTC2018": ["NTC2018"],
    "ASD": ["ASD"],
}

# Pile resistance factors (compression): base, shaft, total — and correlation factors xi3/xi4
PILE_R = {
    # EN 1997-1 Tables A.6 (driven) / A.7 (bored), R1 / R2 / R4
    "EC7-DA1-C1": {"driven": (1.0, 1.0, 1.0), "bored": (1.25, 1.0, 1.15)},
    "EC7-DA1-C2": {"driven": (1.3, 1.3, 1.3), "bored": (1.6, 1.3, 1.5)},
    "EC7-DA2": {"driven": (1.1, 1.1, 1.1), "bored": (1.1, 1.1, 1.1)},
    "EC7-DA3": {"driven": (1.0, 1.0, 1.0), "bored": (1.0, 1.0, 1.0)},
    # NTC 2018 Tab. 6.4.II, R3
    "NTC2018": {"driven": (1.15, 1.15, 1.15), "bored": (1.35, 1.15, 1.30)},
    "ASD": {"driven": (2.5, 2.5, 2.5), "bored": (2.5, 2.5, 2.5)},
}
# n profiles -> (xi3, xi4)
XI_EC7 = {1: (1.40, 1.40), 2: (1.35, 1.27), 3: (1.33, 1.23), 4: (1.31, 1.20), 5: (1.29, 1.15),
          7: (1.27, 1.12), 10: (1.25, 1.08)}
XI_NTC = {1: (1.70, 1.70), 2: (1.65, 1.55), 3: (1.60, 1.48), 4: (1.55, 1.42), 5: (1.50, 1.34),
          7: (1.45, 1.28), 10: (1.40, 1.21)}


def xi_factors(n_profiles: int, code: str):
    table = XI_NTC if code.startswith("NTC") else XI_EC7
    keys = sorted(k for k in table if k <= max(1, n_profiles))
    return table[keys[-1]]


# ------------------------------------------------------------ combinations
def _variable_groups(cases):
    groups = {}
    for c in cases:
        if c.kind == "Q":
            groups.setdefault(c.group or c.name, []).append(c)
    return groups


def uls_combinations(cases: list[LoadCase], af: ActionFactors, prefix="ULS"):
    """Fundamental combination EN 1990 (6.10) / NTC 2018 (2.5.1), each variable group leading in turn.
    Returns list of (name, {case_name: factor})."""
    perm = {c.name: (af.gG1 if c.kind == "G1" else af.gG2) for c in cases if c.kind in ("G1", "G2")}
    groups = _variable_groups(cases)
    if not groups:
        return [(f"{prefix}-G", dict(perm))]
    out = []
    names = list(groups)
    for lead in names:
        for lead_case in groups[lead]:
            # accompanying: one alternative per other group (take each, product)
            others = [groups[g] for g in names if g != lead]
            for combo in itertools.product(*others) if others else [()]:
                f = dict(perm)
                f[lead_case.name] = af.gQ
                for oc in combo:
                    if oc.psi[0] > 0:
                        f[oc.name] = af.gQ * oc.psi[0]
                out.append((f"{prefix}-{lead_case.name}", f))
    return _dedupe(out)


def sls_combinations(cases: list[LoadCase], kind="characteristic"):
    perm = {c.name: 1.0 for c in cases if c.kind in ("G1", "G2")}
    groups = _variable_groups(cases)
    out = []
    if kind == "quasi-permanent":
        f = dict(perm)
        for g in groups.values():
            c = max(g, key=lambda x: x.psi[2])
            if c.psi[2] > 0:
                f[c.name] = c.psi[2]
        return [("SLS-QP", f)]
    idx = 0 if kind == "characteristic" else 1
    names = list(groups) or [None]
    for lead in names:
        if lead is None:
            return [("SLS-CHAR-G", dict(perm))]
        for lead_case in groups[lead]:
            others = [groups[g] for g in names if g != lead]
            for combo in itertools.product(*others) if others else [()]:
                f = dict(perm)
                f[lead_case.name] = 1.0 if idx == 0 else lead_case.psi[1]
                for oc in combo:
                    psi = oc.psi[0] if idx == 0 else oc.psi[2]
                    if psi > 0:
                        f[oc.name] = psi
                out.append((f"SLS-{'CHAR' if idx == 0 else 'FREQ'}-{lead_case.name}", f))
    return _dedupe(out)


def seismic_combinations(cases: list[LoadCase], e_cases: dict):
    """EN 1990 (6.12b) / NTC 2018 (2.5.5): G1 + G2 + E + sum(psi2 Qk).
    e_cases: {"x": [Ex+ecc, Ex-ecc], "y": [Ey+ecc, Ey-ecc]} case names.
    Directional combination E = Ex ± 0.3 Ey (EN 1998-1 §4.3.3.5.2 / NTC 2018 §7.3.5)."""
    base = {c.name: 1.0 for c in cases if c.kind in ("G1", "G2")}
    for g in _variable_groups(cases).values():
        c = max(g, key=lambda x: x.psi[2])
        if c.psi[2] > 0:
            base[c.name] = c.psi[2]
    out = []
    for main, sec in (("x", "y"), ("y", "x")):
        for e_main in e_cases.get(main, []):
            for s1 in (1, -1):
                for s2 in (1, -1):
                    f = dict(base)
                    f[e_main] = s1 * 1.0
                    if e_cases.get(sec):
                        f[e_cases[sec][0]] = s2 * 0.3
                    out.append((f"SEIS-{e_main}{'+' if s1 > 0 else '-'}0.3{sec}{'+' if s2 > 0 else '-'}", f))
    return out


def _dedupe(combos):
    seen, out = set(), []
    for name, f in combos:
        key = tuple(sorted((k, round(v, 6)) for k, v in f.items()))
        if key not in seen:
            seen.add(key)
            out.append((name, f))
    return out


# ------------------------------------------------------------ seismic action
EC8_TYPE1 = {  # EN 1998-1 Table 3.2: S, TB, TC, TD
    "A": (1.0, 0.15, 0.4, 2.0), "B": (1.2, 0.15, 0.5, 2.0), "C": (1.15, 0.20, 0.6, 2.0),
    "D": (1.35, 0.20, 0.8, 2.0), "E": (1.4, 0.15, 0.5, 2.0),
}


def topography_factor(slope_deg: float, ridge: bool = False) -> tuple[str, float]:
    """NTC 2018 Tab. 3.2.III / 3.2.V (crest values)."""
    if slope_deg <= 15:
        return "T1", 1.0
    if ridge:
        return ("T3", 1.2) if slope_deg <= 30 else ("T4", 1.4)
    return "T2", 1.2


def ntc_spectrum_params(ag_g: float, F0: float, Tc_star: float, ground: str, ST: float = 1.0):
    """NTC 2018 §3.2.3.2 — Tab. 3.2.IV."""
    x = F0 * ag_g
    ground = ground.upper()
    if ground == "A":
        Ss, Cc = 1.0, 1.0
    elif ground == "B":
        Ss, Cc = min(max(1.40 - 0.40 * x, 1.0), 1.20), 1.10 * Tc_star ** -0.20
    elif ground == "C":
        Ss, Cc = min(max(1.70 - 0.60 * x, 1.0), 1.50), 1.05 * Tc_star ** -0.33
    elif ground == "D":
        Ss, Cc = min(max(2.40 - 1.50 * x, 0.90), 1.80), 1.25 * Tc_star ** -0.50
    elif ground == "E":
        Ss, Cc = min(max(2.00 - 1.10 * x, 1.0), 1.60), 1.15 * Tc_star ** -0.40
    else:
        raise ValueError(f"Unknown ground category {ground}")
    TC = Cc * Tc_star
    return {"code": "NTC2018", "ag": ag_g, "F0": F0, "Ss": Ss, "ST": ST, "S": Ss * ST, "Cc": Cc,
            "TB": TC / 3.0, "TC": TC, "TD": 4.0 * ag_g + 1.6}


def ec8_spectrum_params(ag_g: float, ground: str, ST: float = 1.0):
    S, TB, TC, TD = EC8_TYPE1[ground.upper()]
    return {"code": "EC8", "ag": ag_g, "F0": 2.5, "S": S * ST, "TB": TB, "TC": TC, "TD": TD}


def design_spectrum(T: float, p: dict, q: float, beta: float = 0.2) -> float:
    """Design spectral acceleration Sd(T) in g.
    EC8: EN 1998-1 eqs (3.13)–(3.16).  NTC: elastic shape with eta = 1/q (§3.2.3.5), Sd >= 0.2 ag."""
    ag, S, TB, TC, TD = p["ag"], p["S"], p["TB"], p["TC"], p["TD"]
    if p["code"] == "EC8":
        if T <= TB:
            v = ag * S * (2 / 3 + T / TB * (2.5 / q - 2 / 3))
        elif T <= TC:
            v = ag * S * 2.5 / q
        elif T <= TD:
            v = max(ag * S * 2.5 / q * TC / T, beta * ag)
        else:
            v = max(ag * S * 2.5 / q * TC * TD / T ** 2, beta * ag)
        return v
    F0, eta = p["F0"], 1.0 / q
    if T < TB:
        v = ag * S * eta * F0 * (T / TB + (1 / (eta * F0)) * (1 - T / TB))
    elif T < TC:
        v = ag * S * eta * F0
    elif T < TD:
        v = ag * S * eta * F0 * TC / T
    else:
        v = ag * S * eta * F0 * TC * TD / T ** 2
    return max(v, 0.2 * ag)


def ground_category_from_vs(layers: list[tuple[float, float]]) -> tuple[str, float]:
    """NTC 2018 §3.2.2 / EN 1998-1 §3.1.2. layers: [(thickness m, Vs m/s)] from foundation level.
    Vs,eq over the top 30 m (or to bedrock with Vs >= 800 m/s)."""
    depth, tt, bedrock = 0.0, 0.0, False
    for h, vs in layers:
        if vs >= 800 and depth > 0:
            bedrock = True
            break
        h_use = min(h, 30.0 - depth)
        if h_use <= 0:
            break
        tt += h_use / vs
        depth += h_use
    if tt == 0:
        return "A", 800.0
    vs_eq = depth / tt
    if vs_eq >= 800:
        cat = "A"
    elif vs_eq >= 360:
        cat = "B"
    elif vs_eq >= 180:
        cat = "C"
    else:
        cat = "D"
    if bedrock and depth <= 30 and cat in ("C", "D"):
        cat = "E"   # C/D-type cover on bedrock within 30 m (NTC 2018 Tab. 3.2.II)
    return cat, vs_eq


def fmt(v, unit="", nd=2):
    if v is None:
        return "—"
    if isinstance(v, str):
        return v
    return f"{v:,.{nd}f} {unit}".strip()
