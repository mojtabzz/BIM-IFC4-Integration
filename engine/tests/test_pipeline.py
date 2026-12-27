import ast
import json
from pathlib import Path

from aecpipe.pipeline import run

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "legacy" / "riverside.json"


def test_pipeline_end_to_end(tmp_path):
    R = run(str(EXAMPLE), str(tmp_path))
    for f in ("summary.md", "checks.csv", "results.json", "portal_project.json", "revit/revit_build_spec.json",
              "revit/build_revit_model.py", "revit/mcp_verification.json", "plaxis/plaxis_materials.json",
              "etabs/run_etabs.py"):
        assert (tmp_path / f).exists(), f
    for f in (tmp_path / "revit" / "build_revit_model.py", tmp_path / "etabs" / "run_etabs.py",
              *list((tmp_path / "plaxis").glob("*.py"))):
        ast.parse(f.read_text(encoding="utf-8"))
    spec = json.loads((tmp_path / "revit" / "revit_build_spec.json").read_text(encoding="utf-8"))
    assert spec["expected_counts"]["Structural Columns"] == 72
    assert all("C25/30" in t["name"] for t in spec["family_types"]["footings"])
    names = {m["name"] for m in spec["materials"]}
    assert {"Concrete C30/37", "Rebar B450C", "Steel S355", "Timber GL24h"} <= names
    portal = json.loads((tmp_path / "portal_project.json").read_text(encoding="utf-8"))
    assert portal["stages"] and all(c["result"] in ("pass", "fail", "review")
                                    for s in portal["stages"] for c in s["checks"])
    assert R["summary"]["geotech"]["fail"] == 0
    assert R["summary"]["structure"]["fail"] == 0
