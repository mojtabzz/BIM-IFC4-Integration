import json
import math

import pytest

from aecpipe import materials
from aecpipe.codes import ACTIONS, LoadCase, uls_combinations, seismic_combinations
from aecpipe.geotech.settlement import dynamic_springs, g_reduction_ec8
from aecpipe.geotech.soil import SoilLayer, SoilProfile
from aecpipe.structure import design_ec2, solver
from aecpipe.structure.model import generate

BASE = {"grid_x": [0, 6, 12], "grid_y": [0, 5.5], "storey_heights": [3.5, 3.2], "use": "A",
        "concrete": "C30/37", "rebar": "B450C",
        "columns": [{"storeys": [1, 2], "b": 0.4, "h": 0.4}], "beams": {"b": 0.3, "h": 0.5},
        "slab_thickness": 0.2,
        "loads": {"G2_floor": 2.5, "G2_roof": 2.0, "facade_line": 6.0, "Q_floor": 2.0, "Q_roof": 0.5, "snow": 1.0}}


def test_uls_combination_factors_ntc():
    cases = [LoadCase("G1", "G1"), LoadCase("G2", "G2"), LoadCase("Q", "Q", "A"),
             LoadCase("Qroof", "Q", "H"), LoadCase("S", "Q", "snow")]
    combos = dict(uls_combinations(cases, ACTIONS["NTC-A1"]))
    lead_q = combos["ULS-Q"]
    assert lead_q == {"G1": 1.3, "G2": 1.5, "Q": 1.5, "S": 0.75}   # psi0 roof = 0 -> omitted
    assert combos["ULS-S"]["Q"] == pytest.approx(1.05)


def test_seismic_combinations_directional():
    cases = [LoadCase("G1", "G1"), LoadCase("Q", "Q", "A"), LoadCase("Ex+", "E"), LoadCase("Ey+", "E")]
    combos = seismic_combinations(cases, {"x": ["Ex+"], "y": ["Ey+"]})
    assert len(combos) == 8
    f = combos[0][1]
    assert f["Q"] == 0.3 and abs(f["Ex+"]) == 1.0 and abs(f["Ey+"]) == 0.3


def test_equilibrium_gravity_and_lateral():
    m = generate(BASE)
    m.level_loads["L"] = {1: (100.0, 0.0, 0.0), 2: (50.0, 0.0, 0.0)}
    r = solver.run_cases(m, ["G1", "Q", "L"])
    for case in ("G1", "Q"):
        applied = sum(m.level_weight({case: 1.0})[1:])
        base_half_cols = 0.0
        if case == "G1":   # half of storey-1 column weight goes straight to the base
            base_half_cols = len(m.base_nodes) * m.concrete.unit_weight * 0.16 * 3.5 / 2
        assert sum(v[2] for v in r[case]["react"].values()) == pytest.approx(applied + base_half_cols, rel=1e-6)
    assert sum(v[0] for v in r["L"]["react"].values()) == pytest.approx(-150.0, rel=1e-6)


def test_beam_moments_approach_fixed_end_with_rigid_columns():
    spec = dict(BASE, grid_x=[0, 6], grid_y=[0, 6], storey_heights=[3.0],
                columns=[{"storeys": [1, 1], "b": 3.0, "h": 3.0}], beam_segments=8)
    m = generate(spec)
    r = solver.run_cases(m, ["G1"])
    mem = m.members["B-L1-A-12"]
    w = m.loads["G1"]["udl"][mem.elements[0]]
    Ms = []
    for e in mem.elements:
        v = r["G1"]["ele"][e]
        Ms += [v[4], -v[10]]
    L = 6.0
    # columns 3 m wide: clear span ~3 m inside the column faces is not modelled (centre-line model);
    # with very stiff columns the beam is close to fixed-fixed over the centre-line span
    assert min(Ms) == pytest.approx(-w * L ** 2 / 12, rel=0.12)
    assert max(Ms) == pytest.approx(w * L ** 2 / 24, rel=0.25)


def test_ec2_beam_flexure_hand_calc():
    c, s = materials.get("C30/37"), materials.get("B450C")
    r = design_ec2.beam_flexure(170.0, 0.30, 0.50, c, s)
    fcd, fyd, d = 0.85 * 30 / 1.5, 450 / 1.15, 450.0
    mu = 170e6 / (300 * d * d * fcd)
    xi = (0.8 - math.sqrt(0.64 - 1.28 * mu)) / 0.64
    As = 170e6 / (fyd * d * (1 - 0.4 * xi))
    assert r["As"] == pytest.approx(As, rel=1e-4)
    assert r["As_comp"] == 0.0


def test_column_pure_compression_capacity():
    c, s = materials.get("C30/37"), materials.get("B450C")
    pts, N0 = design_ec2.nm_curve(0.4, 0.4, 1600.0, c, s)
    assert N0 == pytest.approx((c.design["fcd"] * 160000 + 1600 * min(s.design["fyd"], 400)) / 1000, rel=1e-6)
    assert design_ec2.mrd_at(pts, 0.4 * N0) > design_ec2.mrd_at(pts, 0.9 * N0)


def test_column_bars_are_symmetric():
    bars, area = design_ec2.column_bars(2500)
    assert int(bars.split("Ø")[0]) in design_ec2.COLUMN_BAR_COUNTS and area >= 2500


def test_dynamic_springs_gazetas():
    p = SoilProfile([SoilLayer("Sand", 30, gamma=19.62, gamma_sat=19.62, Vs=200, nu=0.3)], gwt=99)
    k = dynamic_springs(p, 2.0, 2.0, 1.0, alpha_S=0.0)
    G = 2.0 * 200 ** 2
    R = math.sqrt(4 / math.pi)
    assert k["kz"] == pytest.approx(4 * G * R / 0.7, rel=1e-6)
    assert g_reduction_ec8(0.2) == pytest.approx(0.5)
