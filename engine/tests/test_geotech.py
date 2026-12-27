import math

import pytest

from aecpipe.codes import LoadCase, ground_category_from_vs, ntc_spectrum_params, design_spectrum
from aecpipe.geotech import bearing, earth_pressure, piles, settlement
from aecpipe.geotech.shallow import Footing, FootingActions, verify_footing, design_footing
from aecpipe.geotech.soil import SoilLayer, SoilProfile


def sand_profile(gwt=10.0):
    return SoilProfile([SoilLayer("Sand", 30.0, "granular", 18.0, 20.0, phi=30.0, c=0.0, E=30000, nu=0.3)], gwt)


def test_bearing_factors_phi30():
    Nc, Nq, Ng = bearing.factors(30.0)
    assert Nq == pytest.approx(18.40, abs=0.01)
    assert Nc == pytest.approx(30.14, abs=0.01)
    assert Ng == pytest.approx(20.09, abs=0.01)   # EC7 Annex D: 2(Nq-1)tan(phi)


def test_undrained_strip_limit():
    r = bearing.undrained(2.0, 1e6, 50.0, 0.0)
    assert r["q_ult"] == pytest.approx((math.pi + 2) * 50.0, rel=1e-4)


def test_newmark_corner_influence():
    assert settlement.corner_influence(1.0, 1.0) == pytest.approx(0.1752, abs=1e-4)
    assert settlement.corner_influence(2.0, 2.0) == pytest.approx(0.2325, abs=2e-4)
    # large m,n -> 0.25 (quarter of surface load)
    assert settlement.corner_influence(100, 100) == pytest.approx(0.25, abs=1e-3)


def test_earth_pressure_coefficients():
    assert earth_pressure.ka_rankine(30) == pytest.approx(1 / 3, rel=1e-6)
    assert earth_pressure.kp_rankine(30) == pytest.approx(3.0, rel=1e-6)
    assert earth_pressure.k0(30) == pytest.approx(0.5, rel=1e-6)
    # Coulomb with no friction, vertical wall, level backfill = Rankine
    assert earth_pressure.ka_coulomb(30) == pytest.approx(1 / 3, rel=1e-6)


def test_effective_stress_with_water():
    p = SoilProfile([SoilLayer("A", 10, gamma=18, gamma_sat=20)], gwt=2.0)
    assert p.sigma_v(5) == pytest.approx(2 * 18 + 3 * 20)
    assert p.sigma_v_eff(5) == pytest.approx(2 * 18 + 3 * 20 - 3 * 9.81)


def test_consolidation_settlement_hand_calc():
    # 2 m NC clay, Cc=0.3, e0=1.0, sigma'0 at mid = 2*0.5*(19-9.81)... compare with hand formula
    clay = SoilLayer("Clay", 2.0, "cohesive", 19, 19, phi=25, Cc=0.3, Cr=0.05, e0=1.0, ocr=1.0, E=5000)
    p = SoilProfile([clay, SoilLayer("Rock", 20, phi=40, E=1e7)], gwt=0.0)
    r = settlement.footing_settlement(p, 100.0, 100.0, 0.0, 50.0, dz=0.1, z_max=2.0)
    hand = 0.0
    for k in range(20):
        z = 0.05 + 0.1 * k
        s0 = (19 - 9.81) * z
        hand += 0.1 * 0.3 / 2.0 * math.log10((s0 + 50.0) / s0)
    assert r["consolidation"] == pytest.approx(hand, rel=0.02)


def test_consolidation_time():
    # U = 50 % -> Tv = 0.197
    assert settlement.consolidation_time(1.0, 1.0, 0.5) == pytest.approx(math.pi / 4 * 0.25, rel=1e-6)


def test_footing_concentric_bearing_matches_annex_d():
    p = sand_profile()
    fo = Footing(2.0, 2.0, 1.0, 0.5, "F1")
    cases = {"G1": FootingActions(V=1000.0)}
    defs = [LoadCase("G1", "G1")]
    chk, det = verify_footing(fo, p, cases, defs, None, "EC7-DA1")
    brg = [c for c in chk if c.rule == "GEO-BEARING"]
    assert len(brg) == 2  # DA1 C1 and C2
    # hand calc C1: q'=18, gamma=18, B'=L'=2, sq=1.5, sg=0.7
    Nc, Nq, Ng = bearing.factors(30.0)
    qu = 18 * Nq * (1 + math.sin(math.radians(30))) + 0.5 * 18 * 2 * Ng * 0.7
    R = qu * 4
    W = fo.self_weight()
    c1 = [c for c in brg if c.id.endswith("C1")][0]
    assert c1.utilisation == pytest.approx(1.35 * (1000 + W) / R, rel=1e-3)


def test_design_footing_grows_until_pass():
    p = sand_profile()
    cases = {"G1": FootingActions(V=1500.0), "Q": FootingActions(V=500.0, Hx=30.0, My=40.0)}
    defs = [LoadCase("G1", "G1"), LoadCase("Q", "Q", "A")]
    fo, chk, det = design_footing(p, cases, defs, None, "NTC2018", 1.5, 0.5, s_lim=0.025)
    assert det["status"] == "ok"
    assert all(c.result != "fail" for c in chk)
    assert 1.5 <= fo.B <= 3.5


def test_pile_in_clay_alpha():
    p = SoilProfile([SoilLayer("Clay", 30, "cohesive", 19, 19, phi=25, cu=50.0)], gwt=0.0)
    r = piles.pile_resistance(p, 0.6, 10.0, 0.0, "bored")
    assert r["Rb"] == pytest.approx(9 * 50 * math.pi * 0.36 / 4, rel=1e-6)
    assert r["Rs"] > 0


def test_ground_category_and_spectrum():
    cat, vs = ground_category_from_vs([(10, 200), (20, 300)])
    assert cat == "C" and 180 <= vs < 360
    p = ntc_spectrum_params(0.15, 2.45, 0.30, "C")
    assert 1.0 <= p["Ss"] <= 1.5
    assert design_spectrum(p["TB"] + 0.01, p, 1.0) == pytest.approx(0.15 * p["S"] * 2.45, rel=1e-6)
