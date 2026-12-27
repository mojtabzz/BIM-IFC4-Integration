"""File-based run store: every run is a commit with a parent, an intent hash and a bundle hash.

Layout under the data folder:
    runs/<id>.json        commit record
    bundles/<id>.json     full bundle
    signatures/<id>.json  engineer sign-off, if any
"""
from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path

from .bundle import sha256


def _now() -> str:
    """UTC time to the microsecond, so runs made within the same second keep their order."""
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


class RunStore:
    def __init__(self, root: str | Path):
        self.root = Path(root)
        for sub in ("runs", "bundles", "signatures", "exports"):
            (self.root / sub).mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ commits
    def add(self, intent: dict, bundle: dict, parent: str | None = None, message: str = "",
            author: str = "") -> dict:
        if parent and not (self.root / "runs" / f"{parent}.json").exists():
            raise KeyError(f"parent run {parent} not found")
        created = _now()
        intent_hash = sha256(intent)
        bundle_hash = sha256(bundle)
        rid = sha256({"intent": intent_hash, "bundle": bundle_hash, "parent": parent, "created": created})[:10]
        record = {"id": rid, "parent": parent, "created": created, "message": message or "Run",
                  "author": author or "unknown", "intent_hash": intent_hash, "bundle_hash": bundle_hash,
                  "project": intent.get("project", {}).get("name", ""), "summary": bundle["summary"], "counts": bundle["counts"]}
        with self._lock:
            (self.root / "bundles" / f"{rid}.json").write_text(json.dumps(bundle, ensure_ascii=False), encoding="utf-8")
            (self.root / "runs" / f"{rid}.json").write_text(json.dumps(record, ensure_ascii=False, indent=1),
                                                          encoding="utf-8")
        return record

    def list(self) -> list[dict]:
        recs = [json.loads(p.read_text(encoding="utf-8")) for p in (self.root / "runs").glob("*.json")]
        for r in recs:
            r["signed"] = (self.root / "signatures" / f"{r['id']}.json").exists()
        return sorted(recs, key=lambda r: (r["created"], r.get("seq", 0)), reverse=True)

    def record(self, rid: str) -> dict:
        p = self.root / "runs" / f"{rid}.json"
        if not p.exists():
            raise KeyError(rid)
        return json.loads(p.read_text(encoding="utf-8"))

    def bundle(self, rid: str) -> dict:
        p = self.root / "bundles" / f"{rid}.json"
        if not p.exists():
            raise KeyError(rid)
        return json.loads(p.read_text(encoding="utf-8"))

    def verify(self, rid: str) -> bool:
        """True if the stored bundle still matches the hash recorded at commit time."""
        return sha256(self.bundle(rid)) == self.record(rid)["bundle_hash"]

    def ifc(self, rid: str) -> Path:
        """Path of the run's IFC file, written on first request (and again after sign-off)."""
        return self.export(rid, "ifc")[0]

    def export(self, rid: str, fmt: str) -> tuple[Path, str]:
        """Path and MIME type of one export of the run, written on first request (again after sign-off)."""
        from .exports import FORMATS, render

        sig = self.signature(rid)
        ext = FORMATS[fmt]["ext"] if fmt in FORMATS else "-all.zip"
        path = self.root / "exports" / rid / f"{fmt}{'-signed' if sig else ''}{ext}"
        mime = FORMATS[fmt]["mime"] if fmt in FORMATS else "application/zip"
        if not path.exists():
            data, mime = render(self.bundle(rid), self.record(rid), sig, fmt)
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(path.suffix + ".part")
            tmp.write_bytes(data)
            tmp.replace(path)
        return path, mime

    # --------------------------------------------------------------- signatures
    def signature(self, rid: str) -> dict | None:
        p = self.root / "signatures" / f"{rid}.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None

    def sign(self, rid: str, engineer: str, registration: str, statement: str,
             acknowledged: dict[str, str]) -> dict:
        """Record an engineer's sign-off.

        Refused when any check fails, when a review item has no acknowledgement note, when the bundle no
        longer matches its hash, or when the run is already signed. This is a hash-based record of
        approval; a qualified electronic signature (eIDAS) is a later step.
        """
        rec = self.record(rid)
        bundle = self.bundle(rid)
        if self.signature(rid):
            raise ValueError("run is already signed")
        if not self.verify(rid):
            raise ValueError("bundle does not match its recorded hash")
        if not engineer.strip() or not registration.strip():
            raise ValueError("engineer name and registration number are required")
        fails = [c["id"] for c in bundle["checks"] if c["result"] == "fail"]
        if fails:
            raise ValueError(f"{len(fails)} failing checks: a run with failures cannot be signed")
        reviews = [c["id"] for c in bundle["checks"] if c["result"] == "review"]
        missing = [cid for cid in reviews if not (acknowledged.get(cid) or "").strip()]
        if missing:
            raise ValueError(f"{len(missing)} review items need an acknowledgement note: {', '.join(missing[:5])}"
                             + (" …" if len(missing) > 5 else ""))
        signed_at = _now()
        sig = {"run_id": rid, "bundle_hash": rec["bundle_hash"], "intent_hash": rec["intent_hash"],
               "engineer": engineer.strip(), "registration": registration.strip(), "statement": statement.strip(),
               "acknowledged": {k: acknowledged[k].strip() for k in reviews}, "signed_at": signed_at}
        sig["seal"] = sha256(sig)
        (self.root / "signatures" / f"{rid}.json").write_text(json.dumps(sig, ensure_ascii=False, indent=1),
                                                            encoding="utf-8")
        return sig
