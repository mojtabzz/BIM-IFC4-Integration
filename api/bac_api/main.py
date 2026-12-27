"""Building-as-Code API.

    uvicorn bac_api.main:app --reload

Runs the aecpipe engine on a design intent, stores each run as a commit, diffs runs and records the
engineer's sign-off. When web/dist exists it is served at /, so one process runs the whole app.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from aecpipe.flow import design

from . import __version__
from .bundle import build
from .carto import Carto, CartoError
from .osm import Osm, OsmError
from .diff import diff
from .store import RunStore
from .validate import CODES, GROUND, TOPOGRAPHY, validate

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = Path(os.environ.get("BAC_EXAMPLES", ROOT / "engine" / "examples"))
store = RunStore(os.environ.get("BAC_DATA", ROOT / "data"))
carto = Carto.from_env()
osm = Osm.from_env()

app = FastAPI(title="Building-as-Code API", version=__version__)
app.add_middleware(CORSMiddleware, allow_origins=os.environ.get("BAC_CORS", "http://localhost:5173").split(","),
                   allow_methods=["*"], allow_headers=["*"])


class RunIn(BaseModel):
    intent: dict
    parent: str | None = None
    message: str = ""
    author: str = ""


class SignIn(BaseModel):
    engineer: str
    registration: str
    statement: str = "I have reviewed this run and accept the design as verified."
    acknowledged: dict[str, str] = Field(default_factory=dict)


def _404(rid):
    raise HTTPException(404, f"run {rid} not found")


@app.get("/api/health")
def health():
    return {"ok": True, "version": __version__}


@app.get("/api/options")
def options():
    from aecpipe.architecture import USES
    from aecpipe.flow import APPROACHES

    return {"codes": CODES, "ground_categories": GROUND, "topography": TOPOGRAPHY, "uses": list(USES),
            "approaches": list(APPROACHES)}


# ------------------------------------------------------------------ GIS: OpenStreetMap and CARTO
SOURCES = ("osm", "carto")


def _site(source: str, osm_fn: str, carto_fn: str, *a):
    if source not in SOURCES:
        raise HTTPException(400, {"errors": [f"source must be one of {', '.join(SOURCES)}"]})
    try:
        return getattr(osm, osm_fn)(*a) if source == "osm" else getattr(carto, carto_fn)(*a)
    except (OsmError, CartoError) as exc:
        code = 503 if source == "carto" and not carto.configured else 502
        raise HTTPException(code, {"errors": [str(exc)]})


@app.get("/api/site/config")
def site_config():
    """Site sources this server offers: OpenStreetMap always; CARTO with CARTO_API_BASE_URL and CARTO_API_TOKEN."""
    return {"osm": osm.status(), "carto": carto.status()}


@app.get("/api/site/geocode")
def site_geocode(address: str, country: str = "", source: str = "osm"):
    return _site(source, "geocode", "geocode", address, country)


@app.get("/api/site/buildings")
def site_buildings(lon: float, lat: float, radius: float = 80.0, source: str = "osm"):
    """Existing building outlines around a point (OpenStreetMap, or Overture Maps through CARTO), nearest first."""
    return _site(source, "buildings_near", "buildings_near", lon, lat, radius)


@app.get("/api/site/parcels")
def site_parcels(lon: float, lat: float, radius: float = 40.0, source: str = "osm"):
    """Plots around a point: OpenStreetMap land areas, or the parcel table on the CARTO connection."""
    return _site(source, "areas_near", "parcels_near", lon, lat, radius)


@app.get("/api/examples")
def examples():
    out = []
    for p in sorted(EXAMPLES.glob("*.json")):
        P = json.loads(p.read_text(encoding="utf-8"))
        out.append({"id": p.stem, "name": P["project"]["name"], "type": P["project"].get("type", "")})
    return out


@app.get("/api/examples/{eid}")
def example(eid: str):
    p = EXAMPLES / f"{eid}.json"
    if not p.exists() or p.parent != EXAMPLES:
        raise HTTPException(404, f"example {eid} not found")
    return json.loads(p.read_text(encoding="utf-8"))


@app.post("/api/validate")
def check_intent(intent: dict):
    return {"errors": validate(intent)}


@app.post("/api/runs")
def create_run(body: RunIn):
    errors = validate(body.intent)
    if errors:
        raise HTTPException(422, {"errors": errors})
    try:
        out = design(body.intent)
    except Exception as exc:  # engine errors become readable 422s, not 500s
        raise HTTPException(422, {"errors": [f"engine: {type(exc).__name__}: {exc}"]})
    bundle = build(body.intent, out)
    try:
        record = store.add(body.intent, bundle, body.parent, body.message, body.author)
    except KeyError as exc:
        raise HTTPException(404, str(exc))
    return {"record": record, "bundle": bundle}


@app.get("/api/runs")
def list_runs():
    return store.list()


@app.get("/api/runs/{rid}")
def get_run(rid: str):
    try:
        return {"record": store.record(rid), "bundle": store.bundle(rid), "signature": store.signature(rid),
                "intact": store.verify(rid)}
    except KeyError:
        _404(rid)


@app.get("/api/runs/{rid}/report.md", response_class=PlainTextResponse)
def report(rid: str):
    try:
        return store.bundle(rid)["report_md"]
    except KeyError:
        _404(rid)


@app.get("/api/runs/{rid}/model.ifc")
def model_ifc(rid: str):
    """IFC 4.3 model of the run; cached per run and regenerated once the run is signed."""
    try:
        path = store.ifc(rid)
    except KeyError:
        _404(rid)
    name = store.record(rid)["project"].replace(" ", "-") or "model"
    return FileResponse(path, media_type="application/x-step", filename=f"{name}-{rid}.ifc")


@app.get("/api/exports")
def export_formats():
    """Every export format, grouped, with whether this server can produce it."""
    from .exports import catalogue

    return catalogue()


@app.get("/api/runs/{rid}/export/{fmt}")
def export_run(rid: str, fmt: str):
    from .exports import FORMATS, filename

    if fmt not in FORMATS and fmt != "all":
        raise HTTPException(404, f"unknown export format {fmt}; see /api/exports")
    try:
        rec = store.record(rid)
    except KeyError:
        _404(rid)
    try:
        path, mime = store.export(rid, fmt)
    except RuntimeError as exc:
        raise HTTPException(501, {"errors": [str(exc)]})
    return FileResponse(path, media_type=mime, filename=filename(rec["project"], rid, fmt))


@app.get("/api/diff")
def diff_runs(a: str, b: str):
    try:
        return diff(store.bundle(a), store.bundle(b))
    except KeyError as exc:
        _404(exc.args[0])


@app.post("/api/runs/{rid}/sign")
def sign(rid: str, body: SignIn):
    try:
        return store.sign(rid, body.engineer, body.registration, body.statement, body.acknowledged)
    except KeyError:
        _404(rid)
    except ValueError as exc:
        raise HTTPException(409, str(exc))


DIST = ROOT / "web" / "dist"
if DIST.exists():
    app.mount("/", StaticFiles(directory=DIST, html=True), name="web")
