"""The shape every insight takes, and the check that keeps the model honest.

An insight carries its facts (each traceable to records), the assumptions
behind it, how complete the data was, when it was generated and how
uncertain it is — in words with their reasons, never an unsupported score.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

from app.repositories.base import now

SEVERITIES = ("info", "watch", "act")
UNCERTAINTY = ("low", "moderate", "high")


@dataclass
class Fact:
    statement: str
    value: float | None = None
    unit: str | None = None
    records: list[dict] = field(default_factory=list)  # [{"type": "milk_record"|"animal"|..., "id": ...}] or a query description
    kind: str = "measure"

    def to_dict(self, fid: str) -> dict:
        return {"id": fid, "statement": self.statement, "value": self.value, "unit": self.unit, "kind": self.kind, "records": self.records}


@dataclass
class Insight:
    key: str
    domain: str
    title: str
    summary: str
    severity: str = "info"
    facts: list[Fact] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    completeness: dict | None = None
    uncertainty: dict | None = None
    actions: list[dict] = field(default_factory=list)
    method: str = ""
    subject: dict | None = None
    generated_at: datetime | None = None

    def to_dict(self, prefix: str = "F") -> dict:
        return {"key": self.key, "domain": self.domain, "title": self.title, "summary": self.summary, "severity": self.severity,
                "facts": [f.to_dict(f"{prefix}{i + 1}") for i, f in enumerate(self.facts)], "assumptions": self.assumptions,
                "completeness": self.completeness, "uncertainty": self.uncertainty, "actions": self.actions, "method": self.method,
                "subject": self.subject, "generated_at": (self.generated_at or now()).isoformat()}


def completeness(expected: int, present: int, missing: list[str] | None = None, unit: str = "records") -> dict:
    ratio = round(present / expected, 3) if expected else None
    if expected == 0:
        note = f"No {unit} were expected in this period."
    elif present >= expected:
        note = f"All {expected} expected {unit} are recorded."
    else:
        note = f"{present} of {expected} expected {unit} are recorded; the rest are missing, not zero."
    return {"expected": expected, "present": min(present, expected) if expected else present, "ratio": ratio, "unit": unit,
            "missing": (missing or [])[:10], "note": note}


def uncertainty(level: str, reasons: list[str]) -> dict:
    assert level in UNCERTAINTY
    return {"level": level, "reasons": reasons}


# ------------------------------------------------------------- grounding
_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_CITE = re.compile(r"\[(?:F|E)\d+(?:\s*,\s*(?:F|E)\d+)*\]")
_NUM = re.compile(r"(?<![\w.])[-−]?\d[\d,]*(?:\.\d+)?")
_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫٬", "0123456789.,")


def _numbers(text: str) -> list[str]:
    text = _CITE.sub(" ", _DATE.sub(" ", text.translate(_ARABIC_DIGITS)))
    return [m.group(0).replace("−", "-") for m in _NUM.finditer(text)]


def _value(token: str) -> float | None:
    try:
        return float(token.replace(",", ""))
    except ValueError:
        return None


def evidence_numbers(texts: list[str], values: list[float | None]) -> list[float]:
    out = [v for v in values if v is not None]
    for t in texts:
        out += [v for v in (_value(n) for n in _numbers(t)) if v is not None]
    return out


def ungrounded_numbers(answer: str, allowed: list[float], *, free: tuple[float, ...] = (0, 1, 2, 3)) -> list[str]:
    """Numbers in [answer] not found in the evidence. A number matches when it
    equals an evidence number at the precision it is written with (33.3 and
    33 both match 33.33; 50 does not). Small counting words (0–3) are free."""
    bad = []
    for tok in _numbers(answer):
        v = _value(tok)
        if v is None:
            continue
        av = abs(v)
        if av in free:
            continue
        decimals = len(tok.split(".")[1]) if "." in tok else 0
        tol = 0.5 * 10 ** (-decimals) + 1e-9
        if not any(abs(av - abs(e)) <= tol for e in allowed):
            bad.append(tok)
    return bad
