"""Turn one engine run into the JSON bundle the web app reads.

A bundle is self-contained: the intent that produced it, the analysed geometry, every check, and the
summary report. The web viewer, the checks table, the diff and the sign-off all read only this.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

SCHEMA = "bac.run/2"
_RANK = {"pass": 0, "review": 1, "fail": 2}


def canonical(obj: Any) -> str:
    """Stable JSON text used for hashing (sorted keys, no whitespace)."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def sha256(obj: Any) -> str:
    return hashlib.sha256(canonical(obj).encode("utf-8")).hexdigest()


def _check_dict(c) -> dict:
    return {"id": c.id, "rule": c.rule, "title": c.title, "element": c.element, "measured": c.measured,
            "required": c.required, "result": c.result, "severity": c.severity, "clause": c.clause,
            "utilisation": c.utilisation, "stage": c.stage}


def _element_status(checks: list[dict]) -> dict[str, dict]:
    """Highest utilisation of the verified (pass/fail) checks, and the worst result, per element label.

    Review items are screening flags (slenderness, second-order sensitivity) whose ratio is not a
    demand/capacity, so they set the result but not the utilisation colour."""
    out: dict[str, dict] = {}
    for c in checks:
        e = out.setdefault(c["element"], {"util": None, "result": "pass", "n": 0})
        e["n"] += 1
        u = c["utilisation"]
        if c["result"] != "review" and u is not None and u != float("inf"):
            e["util"] = u if e["util"] is None else max(e["util"], u)
        if _RANK[c["result"]] > _RANK[e["result"]]:
            e["result"] = c["result"]
    return out


def build(intent: dict, run: dict) -> dict:
    """intent: the project (bac.intent/2); run: the dict returned by aecpipe.flow.design."""
    from aecpipe.architecture import buildable_area, frame_to_enu, levels

    R, m = run["results"], run["model"]
    checks = [_check_dict(c) for c in run["checks_arch"] + run.get("checks_geo", []) + run["checks_str"]]
    status = _element_status(checks)
    sp = m.spec
    gx, gy = sp["grid_x"], sp["grid_y"]
    nx, ny = sp["grid_names_x"], sp["grid_names_y"]

    members = []
    for mem in m.members.values():
        st = status.get(mem.label, {})
        members.append({"id": mem.label, "kind": mem.kind, "storey": mem.storey,
                        "p1": [round(v, 3) for v in mem.p1], "p2": [round(v, 3) for v in mem.p2],
                        "b": mem.section.b, "h": mem.section.h, "section": mem.section.name,
                        "grid": mem.grid, "util": st.get("util"), "result": st.get("result", "pass")})

    footings = [{**f, "util": status.get(f["id"], {}).get("util"),
                 "result": status.get(f["id"], {}).get("result", "pass") if f.get("verified") else "review"}
                for f in run["footings"]]
    slab_t = sp.get("slab_thickness", 0.2)
    slabs = [{"id": p.label, "level": p.level, "z": m.levels[p.level][1], "x0": p.x0, "x1": p.x1,
              "y0": p.y0, "y1": p.y1, "t": slab_t} for p in m.panels]

    storeys = {}
    for c in checks:
        if c["element"].startswith("Storey "):
            k = c["element"]
            s = storeys.setdefault(k, {"util": None, "result": "pass"})
            if c["utilisation"] is not None:
                s["util"] = c["utilisation"] if s["util"] is None else max(s["util"], c["utilisation"])
            if _RANK[c["result"]] > _RANK[s["result"]]:
                s["result"] = c["result"]

    S, A = intent["site"], intent["architecture"]
    frame = A.get("frame", {})
    site = {"ground_category": R["site"]["ground_category"], "topography": R["site"]["topography"],
            "ST": R["site"]["ST"], "spectrum": R["site"]["spectrum"], "origin": S["origin"],
            "address": S.get("address", ""), "source": S.get("source", {"kind": "drawn"}),
            "ground": R["site"].get("ground")}
    if S.get("boundary"):
        bld = buildable_area(S["boundary"], S.get("setbacks"))
        site["boundary"] = S["boundary"]
        site["buildable"] = [[round(x, 3), round(y, 3)] for x, y in list(bld.exterior.coords)[:-1]] if not bld.is_empty else []
    architecture = {"frame": frame, "footprint": A["footprint"],
                    "footprint_enu": [[round(x, 3), round(y, 3)] for x, y in frame_to_enu(A["footprint"], frame)],
                    "storeys": A["storeys"], "levels": levels(A["storeys"]), "cores": A.get("cores", []),
                    "bays": sp["bays"], "metrics": run["metrics"]}
    counts = {k: sum(R["summary"][s][k] for s in R["summary"]) for k in ("total", "pass", "review", "fail")}
    bundle = {
        "schema": SCHEMA,
        "intent": intent,
        "summary": R["summary"],
        "counts": counts,
        "site": site,
        "architecture": architecture,
        "modal": {"T1": R["modal"]["T1"]},
        "seismic": {d: {k: v[k] for k in ("T1", "Sd_g", "W", "Fb")} for d, v in R["seismic"].items()},
        "model": {"grid": {"x": gx, "y": gy, "names_x": nx, "names_y": ny},
                  "levels": [{"name": n, "z": z} for n, z in m.levels],
                  "members": members, "footings": footings, "slabs": slabs, "storeys": storeys},
        "reactions": run["reactions"],
        "geotech": R.get("geotech"),
        "design": R["design"],
        "checks": checks,
        "report_md": run["report_md"],
    }
    return json.loads(canonical(bundle))  # plain JSON types only
