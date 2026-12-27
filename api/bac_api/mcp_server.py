"""Building-as-Code MCP server: lets any AI client (Claude, ChatGPT, Cursor, a local model) run and
inspect designs.

    bac-mcp                      # stdio, for Claude Code / Claude Desktop
    bac-mcp --http --port 8001   # streamable HTTP

It shares the run store with the web API (BAC_DATA), so every run an agent makes appears in the
web app's history, with its parent and change note. There is deliberately no tool to sign a run:
agents propose, the engines verify, and only a licensed engineer signs, in the web app.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from aecpipe import architecture as arch
from aecpipe.flow import design

from .bundle import build
from .carto import Carto, CartoError
from .osm import Osm, OsmError
from .diff import diff
from .store import RunStore
from .validate import validate

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = Path(os.environ.get("BAC_EXAMPLES", ROOT / "engine" / "examples"))
store = RunStore(os.environ.get("BAC_DATA", ROOT / "data"))
carto = Carto.from_env()
osm = Osm.from_env()
_RANK = {"pass": 0, "review": 1, "fail": 2}

server = MCPServer(
    "building-as-code",
    instructions=(
        "Design and verify reinforced-concrete buildings to NTC 2018 or the Eurocodes. An intent "
        "(schema bac.intent/2) has a site (plot boundary, setbacks, seismic data), an architecture "
        "(footprint, storeys, grid, cores) and a structure (sections, loads, user-sized footings). Start from "
        "get_example, or find a plot with find_site and set it with apply_site. Then call run_design, or "
        "propose_change on an existing run to make a child run with a few inputs changed. Read results with "
        "get_run, query_checks and get_element, compare with diff_runs, and export with export_ifc. Every run "
        "is stored as a commit that people review in the web app. You cannot sign a run: only a licensed "
        "engineer can, so say what an engineer must review instead of claiming a design is approved. "
        "Footings are sized by you (structure.footings, with per-grid overrides); with a soil profile on the "
        "site (site.soil) the run verifies them for bearing, sliding, eccentricity and settlement."
    ),
)


# --------------------------------------------------------------------------- helpers
def _short_title(t: str) -> str:
    return re.sub(r"\s*\(.*\)$", "", t).strip()


def _summary(record: dict, bundle: dict) -> dict[str, Any]:
    counts = bundle["counts"]
    groups: dict[str, dict] = {}
    for c in bundle["checks"]:
        if c["result"] == "pass":
            continue
        g = groups.setdefault(c["rule"], {"rule": c["rule"], "title": _short_title(c["title"]), "result": "review",
                                          "count": 0, "worst_element": c["element"], "worst": c["measured"],
                                          "clause": c["clause"], "_u": -1.0})
        g["count"] += 1
        if _RANK[c["result"]] > _RANK[g["result"]]:
            g["result"] = c["result"]
        u = c["utilisation"] if c["utilisation"] is not None else 0.0
        if u > g["_u"]:
            g["_u"], g["worst_element"], g["worst"] = u, c["element"], c["measured"]
    issues = sorted(groups.values(), key=lambda g: (-_RANK[g["result"]], -g["count"]))
    for g in issues:
        g.pop("_u")
    verified = [c for c in bundle["checks"] if c["result"] != "review" and c["utilisation"] is not None]
    gov = max(verified, key=lambda c: c["utilisation"], default=None)
    fts = bundle["model"]["footings"]
    return {
        "run_id": record["id"], "parent": record["parent"], "message": record["message"], "author": record["author"],
        "counts": counts,
        "highest_verified_utilisation": gov and {"value": round(gov["utilisation"], 3), "check": _short_title(gov["title"]),
                                                 "element": gov["element"], "clause": gov["clause"]},
        "issues": issues[:15],
        "first_period_s": bundle["modal"]["T1"],
        "base_shear_kN": {d: round(v["Fb"], 1) for d, v in bundle["seismic"].items()},
        "ground_category": bundle["site"]["ground_category"],
        "massing": {k: bundle["architecture"]["metrics"].get(k) for k in
                    ("storeys", "height_m", "footprint_m2", "gfa_m2", "coverage", "far", "outside_grid_m2")},
        "footings": {"count": len(fts), "sizes_m": sorted({f"{f['B']:g} x {f['L']:g} x {f['t']:g}" for f in fts}),
                     "max_design_N_kN": max(f["N_design"] for f in fts),
                     "verified": all(f.get("verified") for f in fts),
                     "max_settlement_mm": max((f.get("settlement_mm") or 0) for f in fts),
                     "note": "sized by the user; verified against the soil profile" if all(f.get("verified") for f in fts)
                     else "sized by the user; no soil profile, so not verified: the actions are for the geotechnical engineer"}
        if fts else None,
        "signed": store.signature(record["id"]) is not None,
        "can_be_signed": counts["fail"] == 0,
    }


_PATH = re.compile(r"([^.\[\]]+)|\[(\d+)\]")


def apply_changes(intent: dict, changes: dict[str, Any]) -> dict[str, Any]:
    """Set values by dotted paths with list indexes, e.g. {"building.columns[0].b": 0.6}."""
    out = copy.deepcopy(intent)
    for path, value in changes.items():
        keys = [int(i) if i else k for k, i in _PATH.findall(path)]
        if not keys:
            raise ValueError(f"empty path: {path!r}")
        node: Any = out
        for k in keys[:-1]:
            node = node[k]
        last = keys[-1]
        if isinstance(node, dict) or (isinstance(node, list) and isinstance(last, int) and last < len(node)):
            node[last] = value
        else:
            raise KeyError(f"cannot set {path!r}")
    return out


def _run(intent: dict, parent: str | None, message: str, author: str) -> dict[str, Any]:
    errors = validate(intent)
    if errors:
        return {"ok": False, "errors": errors}
    try:
        bundle = build(intent, design(intent))
    except ValueError as exc:
        return {"ok": False, "errors": [str(exc)]}
    record = store.add(intent, bundle, parent, message, author)
    return {"ok": True, **_summary(record, bundle)}


def _get(run_id: str) -> tuple[dict, dict]:
    try:
        return store.record(run_id), store.bundle(run_id)
    except KeyError:
        raise ValueError(f"run {run_id} not found; call list_runs for the ids") from None


# --------------------------------------------------------------------------- tools
@server.tool()
def list_examples() -> list[dict[str, Any]]:
    """Sample design intents to start from."""
    out = []
    for p in sorted(EXAMPLES.glob("*.json")):
        P = json.loads(p.read_text(encoding="utf-8"))
        out.append({"id": p.stem, "name": P["project"]["name"], "type": P["project"].get("type", "")})
    return out


@server.tool()
def get_example(example_id: str) -> dict[str, Any]:
    """The full design intent (project JSON) of a sample, to edit and pass to run_design."""
    p = EXAMPLES / f"{example_id}.json"
    if not re.fullmatch(r"[\w-]+", example_id) or not p.exists():
        raise ValueError(f"example {example_id} not found; call list_examples")
    return json.loads(p.read_text(encoding="utf-8"))


@server.tool()
def validate_intent(intent: dict) -> dict[str, Any]:
    """Check a design intent without running the engine. Returns the list of problems, if any."""
    errors = validate(intent)
    return {"valid": not errors, "errors": errors}


@server.tool()
def run_design(intent: dict, message: str, parent_run_id: str | None = None, author: str = "agent") -> dict[str, Any]:
    """Run the engine on a full design intent and store the result as a run.

    Takes about 4 seconds. Returns the run id, check counts, the highest verified utilisation and the
    issues grouped by rule (failures first). message is the change note shown in the history.
    """
    if parent_run_id:
        _get(parent_run_id)
    return _run(intent, parent_run_id, message, author)


@server.tool()
def propose_change(base_run_id: str, changes: dict[str, Any], message: str, author: str = "agent") -> dict[str, Any]:
    """Make a child run of an existing run with some inputs changed: the agent's pull request.

    changes maps dotted paths to new values, for example
    {"site.seismic.ag_g": 0.25, "structure.columns[1].b": 0.5, "architecture.storeys[0].height": 4.0}.
    Lists can be replaced whole, e.g. {"architecture.grid.x": [0, 6, 12, 18, 24]}.
    The result includes the summary of the new run and what changed against the base run.
    """
    _, base_bundle = _get(base_run_id)
    try:
        intent = apply_changes(base_bundle["intent"], changes)
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        return {"ok": False, "errors": [f"could not apply changes: {exc}"]}
    out = _run(intent, base_run_id, message, author)
    if out.get("ok"):
        d = diff(base_bundle, store.bundle(out["run_id"]))
        out["against_base"] = {"counts_before": d["counts"]["before"], "counts_after": d["counts"]["after"],
                               "result_changes": d["result_changes"][:15], "footing_changes": d["footing_changes"][:12]}
    return out


@server.tool()
def list_runs(limit: int = 20) -> list[dict[str, Any]]:
    """Recent runs, newest first, with parent, change note, author, counts and whether signed."""
    out = []
    for r in store.list()[: max(1, min(limit, 200))]:
        c = r["counts"]
        out.append({"run_id": r["id"], "parent": r["parent"], "created": r["created"], "message": r["message"],
                    "author": r["author"], "fail": c["fail"], "review": c["review"], "signed": r["signed"]})
    return out


@server.tool()
def get_run(run_id: str) -> dict[str, Any]:
    """Summary of one run: counts, governing check, issues, periods, base shear, footings, sign-off."""
    record, bundle = _get(run_id)
    out = _summary(record, bundle)
    out["intent"] = bundle["intent"]
    sig = store.signature(run_id)
    if sig:
        out["signature"] = {k: sig[k] for k in ("engineer", "registration", "signed_at", "seal")}
    return out


@server.tool()
def query_checks(run_id: str, result: str | None = None, rule: str | None = None, element: str | None = None,
                 limit: int = 50) -> dict[str, Any]:
    """Filter a run's checks. result: pass, review or fail; rule: e.g. EC8-DRIFT; element: e.g. C-A1-S1."""
    _, bundle = _get(run_id)
    rows = [c for c in bundle["checks"]
            if (not result or c["result"] == result) and (not rule or c["rule"] == rule)
            and (not element or c["element"] == element)]
    rows.sort(key=lambda c: (-_RANK[c["result"]], -(c["utilisation"] or 0)))
    rules = sorted({c["rule"] for c in bundle["checks"]})
    return {"matched": len(rows), "checks": rows[: max(1, min(limit, 500))], "rules_in_run": rules}


@server.tool()
def get_element(run_id: str, element_id: str) -> dict[str, Any]:
    """One column, beam or footing: geometry, section, reinforcement design and all its checks."""
    _, bundle = _get(run_id)
    m = next((x for x in bundle["model"]["members"] if x["id"] == element_id), None)
    f = next((x for x in bundle["model"]["footings"] if x["id"] == element_id), None)
    if not m and not f:
        raise ValueError(f"element {element_id} not in run {run_id}; ids look like C-A1-S1, B-L1-A-12 or F-A1")
    detail: dict = {}
    if m:
        detail = (bundle["design"].get("columns" if m["kind"] == "column" else "beams") or {}).get(element_id, {})
    else:
        detail = {"actions": bundle["reactions"].get(f["grid"], {}),
                  "note": "sized by the user; not verified by the platform"}
    checks = sorted((c for c in bundle["checks"] if c["element"] == element_id),
                    key=lambda c: (-_RANK[c["result"]], -(c["utilisation"] or 0)))
    return {"element": m or f, "design": detail, "checks": checks}


@server.tool()
def diff_runs(run_a: str, run_b: str) -> dict[str, Any]:
    """What changed from run_a to run_b: intent, check counts, results that changed, resized footings."""
    _, a = _get(run_a)
    _, b = _get(run_b)
    d = diff(a, b)
    d["utilisation_changes"] = d["utilisation_changes"][:20]
    d["result_changes"] = d["result_changes"][:30]
    return d


@server.tool()
def export_ifc(run_id: str) -> dict[str, Any]:
    """Write the run's IFC 4.3 model and return its path on this machine, with element counts."""
    _get(run_id)
    path = store.ifc(run_id)
    import ifcopenshell

    f = ifcopenshell.open(str(path))
    counts = {t: len(f.by_type(t)) for t in ("IfcColumn", "IfcBeam", "IfcSlab", "IfcFooting")}
    return {"path": str(path), "bytes": path.stat().st_size, "schema": f.schema_identifier, "elements": counts,
            "note": "Each element has a BaC_Verification property set with the run id and its checks."}


@server.tool()
def find_site(address: str, country: str = "", radius_m: float = 80.0, source: str = "osm") -> dict[str, Any]:
    """Geocode an address and list the building outlines and plots around it. source "osm" (default):
    OpenStreetMap (Nominatim and Overpass), no key needed; "carto": CARTO (Overture buildings, parcel table).
    Polygons are [lon, lat] rings. Pass one to apply_site."""
    try:
        api = osm if source == "osm" else carto
        hits = api.geocode(address, country)
        if not hits:
            return {"ok": False, "errors": [f"no location found for {address!r}"]}
        h = hits[0]
        out = {"ok": True, "source": source, "location": h, "other_matches": hits[1:4],
               "buildings": api.buildings_near(h["lon"], h["lat"], radius_m)[:25]}
        if source == "osm":
            out["plots"] = osm.areas_near(h["lon"], h["lat"], min(radius_m, 60))[:10]
            out["attribution"] = "© OpenStreetMap contributors (ODbL)"
        elif carto.status()["parcels"]:
            out["plots"] = carto.parcels_near(h["lon"], h["lat"], min(radius_m, 60))[:10]
        return out
    except (CartoError, OsmError) as exc:
        return {"ok": False, "errors": [str(exc)]}


@server.tool()
def apply_site(base_run_id: str, polygon_lonlat: list[list[float]], use_as: str, message: str,
               source: str = "carto-building", ref: str = "", address: str = "",
               setback_m: float | None = None, author: str = "agent") -> dict[str, Any]:
    """Set a new site on a run's intent and run it as a child run.

    use_as "plot": the polygon becomes the plot boundary; the building keeps its footprint, grid and cores
    and is centred in the buildable area, aligned with the plot.
    use_as "footprint": the polygon (an existing building outline) becomes the project footprint, with a
    grid fitted to it; the plot is the same outline, without setbacks.
    source: osm-building, osm-area, carto-building, carto-parcel, drawn or upload."""
    _, base = _get(base_run_id)
    P = json.loads(json.dumps(base["intent"]))
    if use_as not in ("plot", "footprint") or len(polygon_lonlat) < 3:
        return {"ok": False, "errors": ["use_as is plot or footprint, and the polygon needs 3+ points"]}
    lon0 = sum(p[0] for p in polygon_lonlat) / len(polygon_lonlat)
    lat0 = sum(p[1] for p in polygon_lonlat) / len(polygon_lonlat)
    enu = arch.lonlat_to_enu(polygon_lonlat, lon0, lat0)
    S, A = P["site"], P["architecture"]
    S.update({"origin": {"lon": round(lon0, 7), "lat": round(lat0, 7)}, "boundary": enu,
              "source": {"kind": source, "ref": ref}, "context": []})
    if address:
        S["address"] = address
    if use_as == "footprint":
        S["setbacks"] = {"default": 0.0, "edges": {}}
        frame, fp = arch.outline_to_footprint(enu)
        A.update({"frame": frame, "footprint": fp, "grid": arch.auto_grid(fp), "cores": []})
    else:
        if setback_m is not None:
            S["setbacks"] = {"default": float(setback_m), "edges": {}}
        A["frame"] = arch.place_on_site(P, enu)
    return _run(P, base_run_id, message, author)


@server.tool()
def list_export_formats() -> list[dict[str, Any]]:
    """Export formats (IFC, BCF, Revit, DXF, DWG, PDF, PNG, GLB, OBJ, FBX, 3DS, XLSX, CSV, JSON, report) and
    whether this server can produce each."""
    from .exports import catalogue

    return catalogue()


@server.tool()
def export_run(run_id: str, fmt: str) -> dict[str, Any]:
    """Write one export of a run (fmt from list_export_formats, or "all" for a zip) and return its path here."""
    _get(run_id)
    try:
        path, mime = store.export(run_id, fmt)
    except KeyError:
        return {"ok": False, "errors": [f"unknown format {fmt}; call list_export_formats"]}
    except RuntimeError as exc:
        return {"ok": False, "errors": [str(exc)]}
    return {"ok": True, "path": str(path), "bytes": path.stat().st_size, "mime": mime}


def main():
    ap = argparse.ArgumentParser(description="Building-as-Code MCP server")
    ap.add_argument("--http", action="store_true", help="serve streamable HTTP instead of stdio")
    ap.add_argument("--port", type=int, default=8001)
    a = ap.parse_args()
    if a.http:
        server.run("streamable-http", port=a.port)
    else:
        server.run("stdio")


if __name__ == "__main__":
    main()
