"""OpenSeesPy back-end: linear static analysis per load case, modal analysis, linear combinations.

Rigid floor diaphragms (master node at the centre of mass of each level), cracked flexural stiffness
(EN 1998-1 §4.3.1(7): 50 % of uncracked by default), fixed bases or soil springs from the geotechnical
module (zeroLength elements).

Sign conventions of the returned internal forces (per element end, local axes):
  N  compression positive; beams: M sagging positive (local z up); V as element shear.
"""
from __future__ import annotations

import math

import openseespy.opensees as ops

from .model import BuildingModel

G = 9.81


def _master_id(m: BuildingModel, lev: int) -> int:
    return 100000 + lev


def centre_of_mass(m: BuildingModel, lev: int, case_factors: dict):
    sx = sy = sw = 0.0
    for case, f in case_factors.items():
        ld = m.loads.get(case)
        if not ld:
            continue
        for e, w in ld["udl"].items():
            el = m.elements[e]
            mem = m.members[el["member"]]
            if mem.kind != "beam" or mem.storey != lev:
                continue
            (x1, y1, _), (x2, y2, _) = m.nodes[el["i"]], m.nodes[el["j"]]
            W = f * w * math.dist((x1, y1), (x2, y2))
            sx += W * (x1 + x2) / 2
            sy += W * (y1 + y2) / 2
            sw += W
    if sw == 0:
        x0, x1, y0, y1 = m.plan
        return (x0 + x1) / 2, (y0 + y1) / 2
    return sx / sw, sy / sw


def build(m: BuildingModel, springs: dict | None = None, mass_factors: dict | None = None):
    ops.wipe()
    ops.model("basic", "-ndm", 3, "-ndf", 6)
    for nid, (x, y, z) in m.nodes.items():
        ops.node(nid, x, y, z)
    E = m.concrete.E * 1000.0          # kPa
    Gm = m.concrete.G * 1000.0
    ops.geomTransf("Linear", 1, 0.0, 0.0, 1.0)      # beams: local z up
    ops.geomTransf("Linear", 2, 1.0, 0.0, 0.0)      # columns: local z = global X (2nd order via theta check)
    for eid, el in m.elements.items():
        mem = m.members[el["member"]]
        s = mem.section
        if mem.kind == "beam":
            Iy, Iz, tr = s.b * s.h ** 3 / 12, s.h * s.b ** 3 / 12, 1
            f = m.modifiers["beam"]
        else:
            Iy, Iz, tr = s.h * s.b ** 3 / 12, s.b * s.h ** 3 / 12, 2   # Iy about local y (bending in X)
            f = m.modifiers["column"]
        ops.element("elasticBeamColumn", eid, el["i"], el["j"], s.A, E, Gm, s.torsion_J() * 0.2,
                    Iy * f, Iz * f, tr)
    # diaphragms
    nlev = len(m.levels) - 1
    mf = mass_factors or {}
    W = m.level_weight(mf) if mf else [0.0] * (nlev + 1)
    x0, x1, y0, y1 = m.plan
    for lev in range(1, nlev + 1):
        xc, yc = centre_of_mass(m, lev, mf or {"G1": 1.0, "G2": 1.0})
        mid = _master_id(m, lev)
        ops.node(mid, xc, yc, m.levels[lev][1])
        ops.fix(mid, 0, 0, 1, 1, 1, 0)
        if mf:
            mass = W[lev] / G
            Iz = mass * ((x1 - x0) ** 2 + (y1 - y0) ** 2) / 12
            ops.mass(mid, mass, mass, 0.0, 0.0, 0.0, Iz)
        ops.rigidDiaphragm(3, mid, *m.level_nodes[lev])
    # supports
    for g, nid in m.base_nodes.items():
        if springs and g in springs:
            k = springs[g]
            gid = 200000 + nid
            x, y, z = m.nodes[nid]
            ops.node(gid, x, y, z)
            ops.fix(gid, 1, 1, 1, 1, 1, 1)
            mats = []
            for d, key in enumerate(("kx", "ky", "kz", "krx", "kry", "krz")):
                tag = 300000 + nid * 10 + d
                ops.uniaxialMaterial("Elastic", tag, float(k[key]))
                mats.append(tag)
            ops.element("zeroLength", 400000 + nid, gid, nid, "-mat", *mats, "-dir", 1, 2, 3, 4, 5, 6)
        else:
            ops.fix(nid, 1, 1, 1, 1, 1, 1)
    return W


def _apply(m: BuildingModel, case: str):
    ops.timeSeries("Linear", 1)
    ops.pattern("Plain", 1, 1)
    ld = m.loads.get(case, {"udl": {}, "nodal": {}})
    for e, w in ld["udl"].items():
        if m.elements[e]["kind"] == "beam":
            ops.eleLoad("-ele", e, "-type", "-beamUniform", 0.0, -w, 0.0)
        else:
            ops.eleLoad("-ele", e, "-type", "-beamUniform", 0.0, 0.0, -w)
    for nid, vec in ld["nodal"].items():
        ops.load(nid, *vec)
    for lev, (Fx, Fy, Mz) in m.level_loads.get(case, {}).items():
        ops.load(_master_id(m, lev), Fx, Fy, 0.0, 0.0, 0.0, Mz)


def _solve():
    ops.system("UmfPack")
    ops.numberer("RCM")
    ops.constraints("Transformation")
    ops.integrator("LoadControl", 1.0)
    ops.algorithm("Linear")
    ops.analysis("Static")
    if ops.analyze(1) != 0:
        raise RuntimeError("OpenSees static analysis failed")


def run_cases(m: BuildingModel, cases: list[str], springs=None) -> dict:
    """Linear static analysis of each case separately. Returns {case: {ele, react, disp}}."""
    out = {}
    nlev = len(m.levels) - 1
    for case in cases:
        build(m, springs)
        _apply(m, case)
        _solve()
        ops.reactions()
        res = {"ele": {e: ops.eleResponse(e, "localForce") for e in m.elements},
               "react": {g: ops.nodeReaction(n) if not (springs and g in springs)
                         else ops.nodeReaction(200000 + n) for g, n in m.base_nodes.items()},
               "disp": {lev: ops.nodeDisp(_master_id(m, lev)) for lev in range(1, nlev + 1)}}
        out[case] = res
    ops.wipe()
    return out


def modal(m: BuildingModel, mass_factors: dict, n_modes: int = 6, springs=None) -> dict:
    """Modes of the frame with rigid diaphragms. The masses sit only on the diaphragm masters (ux, uy, rz),
    so the problem condenses exactly to 3 DOF per level: the flexibility at the masters comes from one
    unit load per DOF on a single factorisation, then K = F⁻¹ and K φ = ω² M φ is solved with numpy.
    This is the same result as an eigen solve on the full model, and stays fast for large footprints."""
    import numpy as np

    nlev = len(m.levels) - 1
    W = build(m, springs, mass_factors)
    x0, x1, y0, y1 = m.plan
    mass = []
    for lev in range(1, nlev + 1):
        ms = W[lev] / G
        mass += [ms, ms, ms * ((x1 - x0) ** 2 + (y1 - y0) ** 2) / 12]
    nd = 3 * nlev
    comp = (1, 2, 6)                                  # ux, uy, rz at each master
    ops.timeSeries("Constant", 1)
    ops.system("UmfPack")
    ops.numberer("RCM")
    ops.constraints("Transformation")
    ops.integrator("LoadControl", 1.0)
    ops.algorithm("Linear", "-factorOnce")
    ops.analysis("Static")
    F = np.zeros((nd, nd))
    for jd in range(nd):
        lev, c = divmod(jd, 3)
        vec = [0.0] * 6
        vec[comp[c] - 1] = 1.0
        ops.pattern("Plain", 10 + jd, 1)
        ops.load(_master_id(m, lev + 1), *vec)
        if ops.analyze(1) != 0:
            raise RuntimeError("OpenSees unit-load analysis failed")
        for idof in range(nd):
            lv, ci = divmod(idof, 3)
            F[idof, jd] = ops.nodeDisp(_master_id(m, lv + 1), comp[ci])
        ops.remove("loadPattern", 10 + jd)
    ops.wipe()
    K = np.linalg.inv(F)
    K = (K + K.T) / 2
    Mi = 1.0 / np.sqrt(np.array(mass))
    w2, V = np.linalg.eigh(Mi[:, None] * K * Mi[None, :])
    phi = Mi[:, None] * V
    Mv = np.array(mass)
    total = {d: float(Mv[i::3].sum()) for d, i in (("X", 0), ("Y", 1))}
    modes = []
    for k in range(nd):
        T = 2 * math.pi / math.sqrt(w2[k])
        f = phi[:, k]
        gen = float(f @ (Mv * f))
        meff = {}
        for d, i in (("X", 0), ("Y", 1), ("RZ", 2)):
            r = np.zeros(nd)
            r[i::3] = 1.0
            L = float(f @ (Mv * r))
            meff[d] = L * L / gen
        ratio = {d: round(meff[d] / total[d], 3) for d in ("X", "Y")}
        rz = meff["RZ"] / float(Mv[2::3].sum())
        d = max((ratio["X"], "X"), (ratio["Y"], "Y"), (rz, "RZ"))[1]
        modes.append({"mode": k + 1, "T": round(T, 4), "dominant": d, "mass_ratio": ratio})
    # first mode in each direction: the longest-period mode with the largest effective mass there
    # (robust when X and Y are coupled, e.g. a square plan)
    T1 = {}
    for d in ("X", "Y"):
        best = max(modes, key=lambda md: md["mass_ratio"][d])
        T1[d] = best["T"]
    modes = modes[:max(n_modes, 6)]
    return {"modes": modes, "T1": T1, "level_weights": [round(w, 1) for w in W[1:]], "W_total": round(sum(W), 1)}


def combine(results: dict, factors: dict, key: str, item):
    """Linear combination of a result vector (key: ele/react/disp)."""
    vec = None
    for case, f in factors.items():
        if case not in results or not f:
            continue
        v = results[case][key][item]
        vec = [f * a for a in v] if vec is None else [a + f * b for a, b in zip(vec, v)]
    return vec or [0.0] * 12
