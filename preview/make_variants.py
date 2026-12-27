"""Precompute engine runs for the static preview of the web app.

    python preview/make_variants.py            # writes preview/data/
    python preview/make_variants.py --quick    # 4 variants, for testing

The preview page cannot run Python, so it reads these results instead. Each variant changes four
inputs of the sample project: storey count, seismic ag, soil profile (the ground category follows from
it) and lower-storey column size.
The web app rebuilds the same intent in variantIntent() (web/src/api/client.ts); keep them in step.
"""
from __future__ import annotations

import argparse
import copy
import gzip
import json
import math
from multiprocessing import Pool
from pathlib import Path

from aecpipe.flow import design
from bac_api.bundle import build
from bac_api.validate import validate

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "preview" / "data"
BASE = json.loads((ROOT / "engine" / "examples" / "riverside.json").read_text(encoding="utf-8"))

AXES = {
    "storeys": [3, 4, 5, 6, 7, 8],
    "ag_g": [0.05, 0.10, 0.15, 0.20, 0.25, 0.30],
    "soil": [{"id": "riverside", "name": "Sand over clay"}, {"id": "softclay", "name": "Soft clay over sand"}],
    "column": [0.50, 0.60],
}
SOILS = {
    "riverside": BASE["site"]["soil"],
    "softclay": {
        "groundwater_depth": 1.5,
        "layers": [
            {"name": "Made ground", "thickness": 1.0, "kind": "fill", "gamma": 18.0, "gamma_sat": 19.0,
             "phi": 26, "c": 0, "E": 6000, "nu": 0.3, "Vs": 130},
            {"name": "Soft silty clay", "thickness": 7.0, "kind": "cohesive", "gamma": 17.5, "gamma_sat": 18.0,
             "phi": 22, "c": 2, "cu": 35, "E": 6000, "nu": 0.35, "Cc": 0.34, "Cr": 0.05, "e0": 1.05,
             "ocr": 1.3, "cv": 1.2, "Vs": 150},
            {"name": "Medium dense sand", "thickness": 6.0, "kind": "granular", "gamma": 18.5, "gamma_sat": 20.0,
             "phi": 33, "c": 0, "E": 32000, "nu": 0.3, "Vs": 270, "N60": 20, "fines": 8, "psi": 3},
            {"name": "Dense gravelly sand", "thickness": 16.0, "kind": "granular", "gamma": 20.0, "gamma_sat": 21.0,
             "phi": 37, "c": 0, "E": 70000, "nu": 0.3, "Vs": 430, "N60": 42, "psi": 7},
        ],
    },
}


def key(n: int, ag: float, soil: str, col: float) -> str:
    return f"s{n}-a{ag:.2f}-{soil}-c{col:.2f}"


def intent(n: int, ag: float, soil: str, col: float) -> dict:
    P = copy.deepcopy(BASE)
    lower = math.ceil(n / 2)
    P["architecture"]["storeys"] = [{"name": "Ground", "height": 3.6, "use": "residential"}] + [
        {"name": f"Level {k}", "height": 3.2, "use": "residential"} for k in range(1, n)]
    P["structure"]["columns"] = [{"storeys": [1, lower], "b": col, "h": col}]
    if n > lower:
        up = round(col - 0.1, 2)
        P["structure"]["columns"].append({"storeys": [lower + 1, n], "b": up, "h": up})
    P["site"]["seismic"]["ag_g"] = ag
    P["site"]["soil"] = copy.deepcopy(SOILS[soil])
    P["site"]["ground_category"] = "auto"
    P["project"]["type"] = f"{n}-storey RC moment frame, residential"
    return P


def one(args):
    n, ag, ground, col = args
    k = key(n, ag, ground, col)
    P = intent(n, ag, ground, col)
    errs = validate(P)
    if errs:
        return k, None, errs
    try:
        b = build(P, design(P))
    except Exception as exc:  # keep going; the manifest lists only variants that ran
        return k, None, [f"{type(exc).__name__}: {exc}"]
    data = gzip.compress(json.dumps(b, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 9)
    (OUT / "v" / f"{k}.bin").write_bytes(data)
    c = b["counts"]
    return k, f"v/{k}.bin", [f"fail {c['fail']}, review {c['review']}"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--jobs", type=int, default=2)
    a = ap.parse_args()
    (OUT / "v").mkdir(parents=True, exist_ok=True)
    for old in (OUT / "v").glob("*.bin"):
        old.unlink()
    jobs = [(n, ag, g["id"], c) for n in AXES["storeys"] for ag in AXES["ag_g"] for g in AXES["soil"] for c in AXES["column"]]
    if a.quick:
        jobs = [(6, 0.15, "riverside", 0.5), (6, 0.25, "riverside", 0.5), (6, 0.15, "softclay", 0.5), (4, 0.15, "riverside", 0.6)]
    variants, problems = {}, {}
    with Pool(a.jobs) as pool:
        for i, (k, f, note) in enumerate(pool.imap_unordered(one, jobs), 1):
            if f:
                variants[k] = f
            else:
                problems[k] = note
            print(f"[{i}/{len(jobs)}] {k}: {'; '.join(note)}", flush=True)
    base = intent(6, 0.15, "riverside", 0.5)
    base["project"] = BASE["project"]
    manifest = {"base": base, "axes": AXES, "soils": SOILS, "variants": dict(sorted(variants.items())), "problems": problems}
    (OUT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(variants)} variants written, {len(problems)} skipped")


if __name__ == "__main__":
    main()
