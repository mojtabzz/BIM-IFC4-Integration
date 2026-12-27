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
    bad["architecture"]["storeys"] = bad["architecture"]["storeys"] + [{"name": "Level 6", "height": 3.2}]
    bad["architecture"]["grid"]["x"] = [0, 6, 4, 18]
    bad["architecture"]["footprint"] = [[0, 0], [10, 10], [10, 0], [0, 10]]
    bad["site"]["ground_category"] = "Z"
    errs = validate(bad)
    assert any("no column size for storey 7" in e for e in errs)
    assert any("grid lines must increase" in e for e in errs)
    assert any("crosses itself" in e for e in errs)
    assert any("ground_category" in e for e in errs)
    assert validate({"project": {}}) and "bac.intent/2" in validate({"project": {}})[0]
    r = client.post("/api/runs", json={"intent": bad})
    assert r.status_code == 422


def test_run_bundle(first_run, intent):
    b = first_run["bundle"]
    assert b["schema"] == "bac.run/2"
    assert len(b["checks"]) == b["counts"]["total"]
    A = intent["architecture"]
    nodes = len(A["grid"]["x"]) * len(A["grid"]["y"])
    assert sum(1 for m in b["model"]["members"] if m["kind"] == "column") == nodes * len(A["storeys"])
    assert len(b["model"]["footings"]) == nodes and set(b["reactions"]) == {f["grid"] for f in b["model"]["footings"]}
    assert b["architecture"]["metrics"]["gfa_m2"] == 1188.0 and b["site"]["buildable"]
    assert any(c["rule"] == "ARCH-SETBACK" for c in b["checks"])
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
    columns = [c for c in f.by_type("IfcColumn") if c.ObjectType != "PEDESTAL"]
    assert len(columns) + len(f.by_type("IfcBeam")) == len(model["members"])
    assert len(f.by_type("IfcFooting")) == len(model["footings"])
    log = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(f, log)
    assert log.statements == []
    col = f.by_type("IfcColumn")[0]
    ver = ue.get_psets(col)["BaC_Verification"]
    assert ver["RunId"] == rid and ver["BundleHash"] == first_run["record"]["bundle_hash"]


def test_geotech_validation_of_footings(first_run):
    b = first_run["bundle"]
    rules = {c["rule"] for c in b["checks"]}
    assert {"GEO-BEARING", "GEO-SLIDING", "GEO-SETTLEMENT", "GEO-LIQUEFACTION-SCREEN", "GEO-ANGULAR-DISTORTION"} <= rules
    assert b["summary"]["geotech"]["fail"] == 0 and b["site"]["ground"]["category"] == "C"
    assert all(f["verified"] and f["settlement_mm"] > 0 for f in b["model"]["footings"])
    assert b["counts"]["total"] == sum(v["total"] for v in b["summary"].values())


def test_carto_endpoints_need_configuration():
    cfg = client.get("/api/site/config").json()
    assert cfg["carto"]["configured"] is False and cfg["osm"]["configured"] is True
    r = client.get("/api/site/geocode", params={"address": "Via Rizzoli 1, Bologna", "source": "carto"})
    assert r.status_code == 503 and "CARTO_API_TOKEN" in r.json()["detail"]["errors"][0]


def test_exports_without_cairo_skip_pdf_and_png(monkeypatch):
    from bac_api.exports import availability, drawings

    def missing():
        raise ImportError("no cairo")
    monkeypatch.setattr(drawings, "cairo_lib", missing)
    av = availability()
    assert not av["pdf"]["available"] and not av["png"]["available"] and av["dxf"]["available"]
