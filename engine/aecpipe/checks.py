"""Check records in the audit portal's format (rule, clause, measured, required, result)."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass
class Check:
    id: str
    rule: str
    title: str
    element: str
    measured: str
    required: str
    result: str          # pass | fail | review
    severity: str        # critical | major | minor
    clause: str
    utilisation: float | None = None
    stage: str = ""
    detail: dict = field(default_factory=dict)

    def as_portal(self) -> dict:
        d = asdict(self)
        d.pop("detail", None)
        d.pop("stage", None)
        d.pop("utilisation", None)
        return d


def ratio_check(cid, rule, title, element, demand, capacity, unit, clause, stage,
                severity="critical", nd=1, label_d=None, label_c=None, review_band=None, detail=None):
    """Build a check from demand <= capacity. review_band: (lo, hi) utilisation band that gives 'review'."""
    u = demand / capacity if capacity and capacity > 0 else float("inf")
    if u <= 1.0:
        res = "pass"
    else:
        res = "fail"
    if review_band and review_band[0] < u <= review_band[1]:
        res = "review"
    return Check(
        id=cid, rule=rule, title=title, element=element,
        measured=label_d or f"{demand:,.{nd}f} {unit}".strip(),
        required=label_c or f"≤ {capacity:,.{nd}f} {unit}".strip(),
        result=res, severity=severity, clause=clause, utilisation=round(u, 3), stage=stage,
        detail=detail or {},
    )


def summarise(checks: list[Check]) -> dict:
    out = {"total": len(checks), "pass": 0, "fail": 0, "review": 0}
    for c in checks:
        out[c.result] += 1
    worst = max((c for c in checks if c.utilisation is not None), key=lambda c: c.utilisation, default=None)
    out["max_utilisation"] = worst.utilisation if worst else None
    out["governing"] = f"{worst.rule} @ {worst.element}" if worst else None
    return out
