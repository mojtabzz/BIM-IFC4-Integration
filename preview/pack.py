"""Copy the precomputed variants into the built preview, as JSON files the static host accepts.

    python preview/pack.py            # after `npm run build:preview` in web/

Variants are grouped by storey count, one file each (v/s6.json = {key: {"gz": base64 gzip}}), so the
preview has a handful of data files; the browser fetches a file once and inflates the variant it needs.
"""
import base64
import json
import shutil
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "preview" / "data"
DST = ROOT / "web" / "dist-preview" / "data"

manifest = json.loads((SRC / "manifest.json").read_text(encoding="utf-8"))
if DST.exists():
    shutil.rmtree(DST)
(DST / "v").mkdir(parents=True)
groups: dict[str, dict] = defaultdict(dict)
for key, rel in list(manifest["variants"].items()):
    group = key.split("-")[0]                      # s3 … s8
    groups[group][key] = {"gz": base64.b64encode((SRC / rel).read_bytes()).decode("ascii")}
    manifest["variants"][key] = f"v/{group}.json#{key}"
for group, items in groups.items():
    (DST / "v" / f"{group}.json").write_text(json.dumps(items, separators=(",", ":")), encoding="utf-8")
manifest.pop("problems", None)
(DST / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
total = sum(p.stat().st_size for p in DST.rglob("*") if p.is_file())
print(f"{len(manifest['variants'])} variants packed in {len(groups)} files, {total / 1e6:.1f} MB")
