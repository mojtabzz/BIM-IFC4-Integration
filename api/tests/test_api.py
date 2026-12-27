import copy
import json
import os
import tempfile
from pathlib import Path

import pytest

os.environ["BAC_DATA"] = tempfile.mkdtemp(prefix="bac-test-")

from fastapi.testclient import TestClient  # noqa: E402

from bac_api.main import app, store  # noqa: E402
from bac_api.validate import validate  # noqa: E402

EXAMPLE = Path(__file__).resolve().parents[2] / "engine" / "examples" / "riverside.json"
client = TestClient(app)


@pytest.fixture(scope="module")
def intent():
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def first_run(intent):
    r = client.post("/api/runs", json={"intent": intent, "message": "Baseline", "author": "test"})
    assert r.status_code == 200, r.text
    return r.json()


def test_example_is_valid(intent):
    assert validate(intent) == []


def test_validation_messages(intent):
    bad = copy.deepcopy(intent)
    bad["building"]["storey_heights"] = [3.2] * 7
    bad["building"]["grid_x"] = [0, 6, 4]
    errs = validate(bad)
    assert any("no column size for storey 7" in e for e in errs)
    assert any("grid lines must increase" in e for e in errs)
    r = client.post("/api/runs", json={"intent": bad})
    assert r.status_code == 422


def test_run_bundle(first_run, intent):
    b = first_run["bundle"]
    assert b["schema"] == "bac.run/1"
    assert len(b["checks"]) == b["summary"]["geotech"]["total"] + b["summary"]["structure"]["total"]
    nm = len(intent["building"]["storey_heights"])
    ncol = len(intent["building"]["grid_x"]) * len(intent["building"]["grid_y"]) * nm
    assert sum(1 for m in b["model"]["members"] if m["kind"] == "column") == ncol
    assert len(b["model"]["footings"]) == len(intent["building"]["grid_x"]) * len(intent["building"]["grid_y"])
    assert any(m["util"] for m in b["model"]["members"])
    assert store.verify(first_run["record"]["id"])


def test_history_and_diff(first_run, intent):
    changed = copy.deepcopy(intent)
    changed["site"]["seismic"]["ag_g"] = 0.25
    r = client.post("/api/runs", json={"intent": changed, "parent": first_run["record"]["id"],
                                       "message": "Higher seismic zone"})
    assert r.status_code == 200, r.text
    second = r.json()["record"]
    runs = client.get("/api/runs").json()
    assert runs[0]["id"] == second["id"] and runs[0]["parent"] == first_run["record"]["id"]
    d = client.get("/api/diff", params={"a": first_run["record"]["id"], "b": second["id"]}).json()
    assert {"path": "site.seismic.ag_g", "before": 0.15, "after": 0.25} in d["intent"]
    assert d["utilisation_changes"]


def test_sign_requires_acknowledged_reviews(first_run):
    rid = first_run["record"]["id"]
    body = {"engineer": "Ing. Test", "registration": "RM-0000"}
    r = client.post(f"/api/runs/{rid}/sign", json=body)
    assert r.status_code == 409 and "acknowledgement" in r.json()["detail"]
    reviews = [c["id"] for c in first_run["bundle"]["checks"] if c["result"] == "review"]
    body["acknowledged"] = {cid: "Checked by hand" for cid in reviews}
    r = client.post(f"/api/runs/{rid}/sign", json=body)
    assert r.status_code == 200, r.text
    sig = r.json()
    assert sig["bundle_hash"] == first_run["record"]["bundle_hash"] and len(sig["seal"]) == 64
    assert client.post(f"/api/runs/{rid}/sign", json=body).status_code == 409


def test_ifc_export(first_run):
    import ifcopenshell
    import ifcopenshell.util.element as ue
    import ifcopenshell.validate

    rid = first_run["record"]["id"]
    r = client.get(f"/api/runs/{rid}/model.ifc")
    assert r.status_code == 200 and r.content.startswith(b"ISO-10303-21")
    path = Path(os.environ["BAC_DATA"]) / "check.ifc"
    path.write_bytes(r.content)
    f = ifcopenshell.open(str(path))
    assert f.schema_identifier.startswith("IFC4X3")
    model = first_run["bundle"]["model"]
    assert len(f.by_type("IfcColumn")) + len(f.by_type("IfcBeam")) == len(model["members"])
    assert len(f.by_type("IfcFooting")) == len(model["footings"])
    log = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(f, log)
    assert log.statements == []
    col = f.by_type("IfcColumn")[0]
    ver = ue.get_psets(col)["BaC_Verification"]
    assert ver["RunId"] == rid and ver["BundleHash"] == first_run["record"]["bundle_hash"]
