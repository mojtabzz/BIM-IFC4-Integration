"""Turn one engine run into the JSON bundle the web app reads.

A bundle is self-contained: the intent that produced it, the analysed geometry, every check, and the
summary report. The web viewer, the checks table, the diff and the sign-off all read only this.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

SCHEMA = "bac.run/1"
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
    """intent: the project dict; run: the dict returned by aecpipe.pipeline.execute."""
    R, m = run["results"], run["model"]
    checks = [_check_dict(c) for c in run["checks_geo"] + run["checks_str"]]
    status = _element_status(checks)
    sp = m.spec
    gx, gy = sp["grid_x"], sp["grid_y"]
    nx = sp.get("grid_names_x") or [str(i + 1) for i in range(len(gx))]
    ny = sp.get("grid_names_y") or [chr(65 + i) for i in range(len(gy))]

    members = []
    for mem in m.members.values():
        st = status.get(mem.label, {})
        members.append({"id": mem.label, "kind": mem.kind, "storey": mem.storey,
                        "p1": [round(v, 3) for v in mem.p1], "p2": [round(v, 3) for v in mem.p2],
                        "b": mem.section.b, "h": mem.section.h, "section": mem.section.name,
                        "grid": mem.grid, "util": st.get("util"), "result": st.get("result", "pass")})

    footings = []
    for g, d in sorted(R["footings"].items()):
        ix, iy = nx.index(g[1:]), ny.index(g[0])
        f = d["footing"]
        st = status.get(d["label"], {})
        footings.append({"id": d["label"], "grid": g, "x": gx[ix], "y": gy[iy], "B": f["B"], "L": f["L"],
                         "t": f["t"], "D": f["D"], "settlement_mm": round(d["settlement"]["total"] * 1000, 1),
                         "q_char": d["q_char"], "util": st.get("util"), "result": st.get("result", "pass")})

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

    sg = R["site"]
    bundle = {
        "schema": SCHEMA,
        "intent": intent,
        "summary": R["summary"],
        "site": {"ground_category": sg["ground"]["category"], "vs_eq": sg["ground"]["vs_eq"],
                 "topography": sg["topography"]["category"], "spectrum": sg["spectrum"], "alpha_S": R["alpha_S"]},
        "modal": {"fixed_base": R["modal"]["fixed_base"]["T1"], "on_springs": R["modal"]["on_springs"]["T1"]},
        "seismic": {d: {k: v[k] for k in ("T1", "Sd_g", "W", "Fb")} for d, v in R["seismic"].items()},
        "model": {"grid": {"x": gx, "y": gy, "names_x": nx, "names_y": ny},
                  "levels": [{"name": n, "z": z} for n, z in m.levels],
                  "members": members, "footings": footings, "slabs": slabs, "storeys": storeys},
        "design": R["design"],
        "checks": checks,
        "report_md": run["summary_md"],
    }
    return json.loads(canonical(bundle))  # plain JSON types only
