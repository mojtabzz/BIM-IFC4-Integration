"""Every export of a run is produced and reads back in an independent reader."""
import io
import json
import os
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest

os.environ.setdefault("BAC_DATA", tempfile.mkdtemp(prefix="bac-exp-"))

from fastapi.testclient import TestClient  # noqa: E402

from bac_api.main import app  # noqa: E402

EXAMPLE = Path(__file__).resolve().parents[2] / "engine" / "examples" / "riverside.json"
client = TestClient(app)


@pytest.fixture(scope="module")
def run():
    P = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    r = client.post("/api/runs", json={"intent": P, "message": "Exports", "author": "test"})
    assert r.status_code == 200, r.text
    return r.json()


def get(run, fmt):
    r = client.get(f"/api/runs/{run['record']['id']}/export/{fmt}")
    assert r.status_code == 200, (fmt, r.text[:300])
    assert run["record"]["id"] in r.headers["content-disposition"]
    return r.content


def test_catalogue_lists_every_format():
    fmts = {f["fmt"]: f for f in client.get("/api/exports").json()}
    assert {"ifc", "bcf", "revit", "dxf", "dwg", "pdf", "png", "glb", "obj", "fbx", "3ds", "xlsx", "csv", "all"} <= set(fmts)
    assert fmts["ifc"]["available"]


def test_ifc_is_georeferenced_and_complete(run):
    import ifcopenshell
    import ifcopenshell.validate

    path = Path(os.environ["BAC_DATA"]) / "x.ifc"
    path.write_bytes(get(run, "ifc"))
    f = ifcopenshell.open(str(path))
    log = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(f, log)
    assert log.statements == []
    assert f.by_type("IfcMapConversion")[0].TargetCRS.Name == "EPSG:32632"
    assert len(f.by_type("IfcSpace")) == 6 and len(f.by_type("IfcWall")) == 32 and len(f.by_type("IfcSlab")) == 7
    assert len(f.by_type("IfcFooting")) == 12
    assert len([c for c in f.by_type("IfcColumn") if c.ObjectType == "PEDESTAL"]) == 12


def test_bcf_topics_point_at_ifc_elements(run):
    import ifcopenshell

    z = zipfile.ZipFile(io.BytesIO(get(run, "bcf")))
    assert "bcf.version" in z.namelist()
    markups = [n for n in z.namelist() if n.endswith("markup.bcf")]
    assert markups
    ifc = ifcopenshell.file.from_string(get(run, "ifc").decode("utf-8"))
    guids = {e.GlobalId for e in ifc.by_type("IfcRoot")}
    for m in markups:
        ET.fromstring(z.read(m))
        vp = ET.fromstring(z.read(m.replace("markup.bcf", "viewpoint.bcfv")))
        comps = [c.get("IfcGuid") for c in vp.iter("Component")]
        assert all(g in guids for g in comps)


def test_drawings(run):
    import ezdxf
    from ezdxf import recover

    path = Path(os.environ["BAC_DATA"]) / "x.dxf"
    path.write_bytes(get(run, "dxf"))
    doc, audit = recover.readfile(str(path))
    assert not audit.errors
    assert len([l for l in doc.layouts if l.name != "Model"]) >= 10
    assert {"A-WALL", "S-COLS", "C-PROP"} <= {l.dxf.name for l in doc.layers}
    import pypdf

    pdf = pypdf.PdfReader(io.BytesIO(get(run, "pdf")))
    assert len(pdf.pages) == 10 and round(float(pdf.pages[0].mediabox.width) * 25.4 / 72) == 420   # A3 landscape
    pngs = zipfile.ZipFile(io.BytesIO(get(run, "png")))
    assert len(pngs.namelist()) >= 10 and pngs.read(pngs.namelist()[0])[:8] == b"\x89PNG\r\n\x1a\n"
    _ = ezdxf


def test_meshes(run):
    import trimesh

    glb = get(run, "glb")
    sc = trimesh.load(io.BytesIO(glb), file_type="glb")
    assert len(sc.geometry) > 200
    objz = zipfile.ZipFile(io.BytesIO(get(run, "obj")))
    assert {"model.obj", "model.mtl"} <= set(objz.namelist())
    from bac_api.exports.meshes import assimp
    if assimp():
        assert get(run, "fbx")[:18] == b"Kaydara FBX Binary"
        assert get(run, "3ds")[:2] == b"\x4d\x4d"


def test_schedules_and_revit(run):
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(get(run, "xlsx")))
    assert {"Summary", "Areas", "Columns", "Beams", "Footings", "Concrete", "Checks"} <= set(wb.sheetnames)
    assert wb["Columns"].max_row == 1 + 72
    rv = json.loads(get(run, "revit"))
    assert rv["schema"] == "bac.revit/1" and len(rv["columns"]) == 72 and len(rv["walls"]) == 32
    assert rv["georeference"]["epsg"] == 32632


def test_dwg_needs_a_converter_or_works(run):
    from bac_api.exports.drawings import dwg_converter

    r = client.get(f"/api/runs/{run['record']['id']}/export/dwg")
    if dwg_converter():
        assert r.status_code == 200
    else:
        assert r.status_code == 501 and "ODA File Converter" in r.json()["detail"]["errors"][0]


def test_all_zip(run):
    z = zipfile.ZipFile(io.BytesIO(get(run, "all")))
    names = z.namelist()
    assert any(n.endswith(".ifc") for n in names) and any(n.endswith(".pdf") for n in names)
