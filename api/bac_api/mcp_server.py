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

from aecpipe.pipeline import execute

from .bundle import build
from .diff import diff
from .store import RunStore
from .validate import validate

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = Path(os.environ.get("BAC_EXAMPLES", ROOT / "engine" / "examples"))
store = RunStore(os.environ.get("BAC_DATA", ROOT / "data"))
_RANK = {"pass": 0, "review": 1, "fail": 2}

server = MCPServer(
    "building-as-code",
    instructions=(
        "Design and verify reinforced-concrete buildings to NTC 2018 or the Eurocodes. Start from "
        "get_example, change the intent, and call run_design; or call propose_change on an existing run "
        "to make a child run with a few inputs changed. Read results with get_run, query_checks and "
        "get_element, compare with diff_runs, and export with export_ifc. Every run is stored as a commit "
        "that people review in the web app. You cannot sign a run: only a licensed engineer can, so say "
        "what an engineer must review instead of claiming a design is approved."
    ),
)


# --------------------------------------------------------------------------- helpers
def _short_title(t: str) -> str:
    return re.sub(r"\s*\(.*\)$", "", t).strip()


def _summary(record: dict, bundle: dict) -> dict[str, Any]:
    s = bundle["summary"]
    counts = {k: s["geotech"][k] + s["structure"][k] for k in ("total", "pass", "review", "fail")}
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
        "first_period_s": bundle["modal"]["on_springs"],
        "base_shear_kN": {d: round(v["Fb"], 1) for d, v in bundle["seismic"].items()},
        "ground_category": bundle["site"]["ground_category"],
        "footings_m": {"smallest": min(f["B"] for f in fts), "largest": max(f["B"] for f in fts),
                       "max_settlement_mm": max(f["settlement_mm"] for f in fts)} if fts else None,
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
    bundle = build(intent, execute(intent))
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
    {"site.seismic.ag_g": 0.25, "building.columns[0].b": 0.6, "building.columns[0].h": 0.6}.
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
        s = r["summary"]
        out.append({"run_id": r["id"], "parent": r["parent"], "created": r["created"], "message": r["message"],
                    "author": r["author"], "fail": s["geotech"]["fail"] + s["structure"]["fail"],
                    "review": s["geotech"]["review"] + s["structure"]["review"], "signed": r["signed"]})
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
    design = {}
    if m:
        design = (bundle["design"].get("columns" if m["kind"] == "column" else "beams") or {}).get(element_id, {})
    checks = sorted((c for c in bundle["checks"] if c["element"] == element_id),
                    key=lambda c: (-_RANK[c["result"]], -(c["utilisation"] or 0)))
    return {"element": m or f, "design": design, "checks": checks}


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
