"""Copy the precomputed variants into the built preview, as JSON files the static host accepts.

    python preview/pack.py            # after `npm run build:preview` in web/

Each variant stays gzip-compressed, base64-encoded inside {"gz": "..."}; the browser inflates it.
"""
import base64
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "preview" / "data"
DST = ROOT / "web" / "dist-preview" / "data"

manifest = json.loads((SRC / "manifest.json").read_text(encoding="utf-8"))
if DST.exists():
    shutil.rmtree(DST)
(DST / "v").mkdir(parents=True)
for key, rel in list(manifest["variants"].items()):
    data = (SRC / rel).read_bytes()
    out = f"v/{key}.json"
    (DST / out).write_text(json.dumps({"gz": base64.b64encode(data).decode("ascii")}), encoding="utf-8")
    manifest["variants"][key] = out
manifest.pop("problems", None)
(DST / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
total = sum(p.stat().st_size for p in DST.rglob("*") if p.is_file())
print(f"{len(manifest['variants'])} variants packed, {total / 1e6:.1f} MB")
