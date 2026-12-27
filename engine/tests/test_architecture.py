"""Architecture compiler and the fixed-base design flow (bac.intent/2)."""
import copy
import json
from pathlib import Path

import pytest

from aecpipe import architecture as arch
from aecpipe.flow import design

EXAMPLE = json.loads((Path(__file__).resolve().parents[1] / "examples" / "riverside.json").read_text(encoding="utf-8"))


def test_lonlat_round_trip():
    pts = [[11.33612, 44.50471], [11.3365, 44.5049], [11.3359, 44.5051]]
    enu = arch.lonlat_to_enu(pts, 11.33612, 44.50471)
    back = arch.enu_to_lonlat(enu, 11.33612, 44.50471)
    assert enu[0] == [0.0, 0.0]
    assert all(abs(a - b) < 1e-7 for p, q in zip(pts, back) for a, b in zip(p, q))
    # 0.001° of latitude is about 111 m at 44.5° N
    assert abs(arch.lonlat_to_enu([[11.33612, 44.50571]], 11.33612, 44.50471)[0][1] - 111.1) < 0.3


def test_frame_round_trip_and_fit():
    fr = {"x": 3.0, "y": -2.0, "angle_deg": 15.0}
    pts = [[0, 0], [18, 0], [18, 11]]
    back = arch.enu_to_frame(arch.frame_to_enu(pts, fr), fr)
    assert all(abs(a - b) < 1e-9 for p, q in zip(pts, back) for a, b in zip(p, q))
    rect = arch.frame_to_enu([[0, 0], [30, 0], [30, 12], [0, 12]], fr)
    fit = arch.fit_frame(rect)
    assert abs(fit["angle_deg"] - 15.0) < 1e-3 and abs(fit["x"] - 3.0) < 1e-3 and abs(fit["y"] + 2.0) < 1e-3


def test_setbacks_per_edge():
    square = [[0, 0], [40, 0], [40, 30], [0, 30]]
    a = arch.buildable_area(square, {"default": 3, "edges": {"0": 6}})
    minx, miny, maxx, maxy = a.bounds
    assert (round(minx, 3), round(miny, 3), round(maxx, 3), round(maxy, 3)) == (3, 6, 37, 27)


def test_bays_follow_an_l_shaped_footprint():
    gx, gy = [0, 6, 12, 18], [0, 5.5, 11]
    l_shape = [[0, 0], [18, 0], [18, 5.5], [6, 5.5], [6, 11], [0, 11]]
    assert sorted(arch.bays_in_footprint(gx, gy, l_shape)) == [[0, 0], [0, 1], [1, 0], [2, 0]]


def test_sample_design_runs_without_failures():
    D = design(EXAMPLE)
    s = D["results"]["summary"]
    assert s["architecture"]["fail"] == 0 and s["structure"]["fail"] == 0
    assert len(D["footings"]) == 12 and all(f["N_design"] > 0 for f in D["footings"])
    assert {c.rule for c in D["checks_arch"]} >= {"ARCH-SETBACK", "ARCH-HEIGHT", "ARCH-CORE"}
    assert "Foundation actions" in D["report_md"]


def test_l_shaped_building_has_fewer_members_and_perimeter_facade():
    P = copy.deepcopy(EXAMPLE)
    P["architecture"]["footprint"] = [[0, 0], [18, 0], [18, 5.5], [6, 5.5], [6, 11], [0, 11]]
    P["architecture"]["cores"] = [{"id": "K1", "kind": "stair", "x": 0.8, "y": 6.2, "w": 2.8, "d": 4.4}]
    D = design(P)
    m = D["model"]
    assert len(m.base_nodes) == 10                     # C3 and C4 are outside the L
    assert "C-C3-S1" not in m.members and "C-B4-S1" in m.members
    assert len(m.panels) == 4 * 6
    inner = m.members["B-L1-B-23"]                     # along line B between 2 and 3: bay below only
    assert inner.perimeter


def test_footprint_without_full_bay_is_refused():
    P = copy.deepcopy(EXAMPLE)
    P["architecture"]["footprint"] = [[1, 1], [5, 1], [5, 5], [1, 5]]
    with pytest.raises(ValueError, match="no complete grid bay"):
        design(P)


def test_planning_rules_fail_when_exceeded():
    P = copy.deepcopy(EXAMPLE)
    P["site"]["rules"]["max_height"] = 15.0
    P["architecture"]["frame"]["x"] = -6.0             # pushes the building over the west setback
    checks = {c.rule: c for c in arch.architecture_checks(P)}
    assert checks["ARCH-HEIGHT"].result == "fail"
    assert checks["ARCH-SETBACK"].result == "fail"


def test_footings_unverified_without_soil_profile():
    P = copy.deepcopy(EXAMPLE)
    del P["site"]["soil"]
    P["site"]["ground_category"] = "C"
    D = design(P)
    rules = {c.rule for c in D["checks_geo"]}
    assert rules == {"FOUND-BY-OTHERS"} and not any(f.get("verified") for f in D["footings"])


def test_ground_category_input_is_checked_against_the_soil():
    P = copy.deepcopy(EXAMPLE)
    P["site"]["ground_category"] = "B"
    D = design(P)
    gc = next(c for c in D["checks_geo"] if c.rule == "GEO-GROUND-CATEGORY")
    assert gc.result == "review" and "profile gives C" in gc.measured
    assert D["results"]["site"]["ground_category"] == "B"      # the engineer's input is used, and flagged


def test_soft_clay_fails_the_sample_footings():
    P = copy.deepcopy(EXAMPLE)
    P["site"]["soil"]["layers"][1].update({"kind": "cohesive", "phi": 22, "c": 2, "cu": 30, "E": 5000, "Cc": 0.35, "e0": 1.1})
    D = design(P)
    assert D["results"]["summary"]["geotech"]["fail"] > 0
