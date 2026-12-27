"""Diff two run bundles: what changed in the intent, and what that did to the building and its checks."""
from __future__ import annotations

from typing import Any

UTIL_STEP = 0.05  # utilisation changes smaller than this are not listed


def _flatten(obj: Any, prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.update(_flatten(v, f"{prefix}.{k}" if prefix else str(k)))
    elif isinstance(obj, list) and obj and all(isinstance(v, dict) for v in obj):
        for i, v in enumerate(obj):
            out.update(_flatten(v, f"{prefix}[{i}]"))
    else:
        out[prefix] = obj
    return out


def intent_changes(a: dict, b: dict) -> list[dict]:
    fa, fb = _flatten(a), _flatten(b)
    rows = []
    for k in sorted(set(fa) | set(fb)):
        va, vb = fa.get(k, None), fb.get(k, None)
        if va != vb:
            rows.append({"path": k, "before": va, "after": vb})
    return rows


def diff(a: dict, b: dict) -> dict:
    ca = {c["id"]: c for c in a["checks"]}
    cb = {c["id"]: c for c in b["checks"]}
    changed, util = [], []
    for cid in sorted(set(ca) & set(cb)):
        x, y = ca[cid], cb[cid]
        if x["result"] != y["result"]:
            changed.append({"id": cid, "element": y["element"], "title": y["title"], "before": x["result"],
                            "after": y["result"], "util_before": x["utilisation"], "util_after": y["utilisation"]})
        elif x["utilisation"] is not None and y["utilisation"] is not None and \
                abs(y["utilisation"] - x["utilisation"]) >= UTIL_STEP:
            util.append({"id": cid, "element": y["element"], "title": y["title"],
                         "before": x["utilisation"], "after": y["utilisation"]})
    util.sort(key=lambda r: -abs(r["after"] - r["before"]))
    # what a reviewer must see first: new failures, then fixed failures, then the rest
    changed.sort(key=lambda r: 0 if r["after"] == "fail" else 1 if r["before"] == "fail" else 2)

    fa = {f["id"]: f for f in a["model"]["footings"]}
    fb = {f["id"]: f for f in b["model"]["footings"]}
    footings = [{"id": k, "before": f"{fa[k]['B']:.2f} × {fa[k]['L']:.2f}", "after": f"{fb[k]['B']:.2f} × {fb[k]['L']:.2f}",
                 "settlement_before": fa[k]["settlement_mm"], "settlement_after": fb[k]["settlement_mm"]}
                for k in sorted(set(fa) & set(fb))
                if (fa[k]["B"], fa[k]["L"]) != (fb[k]["B"], fb[k]["L"])]

    def counts(bd):
        s = bd["summary"]
        return {k: s["geotech"][k] + s["structure"][k] for k in ("total", "pass", "review", "fail")}

    def periods(bd):
        return bd["modal"]["on_springs"]

    return {
        "intent": intent_changes(a["intent"], b["intent"]),
        "counts": {"before": counts(a), "after": counts(b)},
        "periods": {"before": periods(a), "after": periods(b)},
        "members": {"before": len(a["model"]["members"]), "after": len(b["model"]["members"])},
        "checks_added": sorted(set(cb) - set(ca)),
        "checks_removed": sorted(set(ca) - set(cb)),
        "result_changes": changed,
        "utilisation_changes": util[:100],
        "footing_changes": footings,
    }
