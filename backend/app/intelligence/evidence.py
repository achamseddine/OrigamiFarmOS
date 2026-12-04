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
QUALITIES = ("verified", "provisional", "unavailable")
UNCERTAINTY = ("low", "moderate", "high")


# What kind of statement each fact is, so a reader never takes a forecast or
# a hypothesis for a measured fact. Assumptions are the insight's
# `assumptions`; recommendations are its `actions` (never carried out by
# Origami: a person decides and acts through the app's own workflows).
CATEGORIES = ("fact", "assumption", "forecast", "hypothesis", "recommendation")
_CATEGORY_OF_KIND = {"forecast": "forecast", "explanation": "hypothesis", "hypothesis": "hypothesis", "possible_explanation": "hypothesis",
                     "assumption": "assumption",
                     "recommendation": "recommendation"}


def category_of(kind: str) -> str:
    return _CATEGORY_OF_KIND.get(kind, "fact")


@dataclass
class Fact:
    statement: str
    value: float | None = None
    unit: str | None = None
    records: list[dict] = field(default_factory=list)  # [{"type": "milk_record"|"animal"|..., "id": ...}] or a query description
    kind: str = "measure"
    verified: str | None = None  # set by verify.py: "records" | "derived" | "none"
    # How far a figure can be relied on (v0.8.31), said beside it, never hidden:
    #   verified     every record it needs is there (milkings, prices, the schedule)
    #   provisional  worked out, but on incomplete or inferred records — the reasons say which
    #   unavailable  cannot be worked out; the value is None and the reasons say why
    quality: str | None = None
    quality_reasons: list[str] = field(default_factory=list)

    @property
    def category(self) -> str:
        return category_of(self.kind)

    def to_dict(self, fid: str) -> dict:
        return {"id": fid, "statement": self.statement, "value": self.value, "unit": self.unit, "kind": self.kind, "category": self.category,
                "verified": self.verified, "records": self.records, "quality": self.quality, "quality_reasons": self.quality_reasons}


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
    withheld_facts: list[str] = field(default_factory=list)  # facts whose records were not found (verify.py)

    def to_dict(self, prefix: str = "F") -> dict:
        from app.intelligence import templates  # deterministic Arabic wording of the title and summary

        ar = templates.arabic(self.title, self.summary)
        return {"key": self.key, "domain": self.domain, "title": self.title, "summary": self.summary, "severity": self.severity,
                "facts": [f.to_dict(f"{prefix}{i + 1}") for i, f in enumerate(self.facts)], "assumptions": self.assumptions,
                "completeness": self.completeness, "uncertainty": self.uncertainty, "actions": self.actions, "method": self.method,
                "subject": self.subject, "generated_at": (self.generated_at or now()).isoformat(),
                "withheld_facts": self.withheld_facts, "i18n": {"ar": ar}}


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
# A number starts after anything but a Latin letter, digit, "_" or ".": Arabic
# glues prefixes to numbers ("و49.8", "لـ5"), and those are numbers too.
_NUM = re.compile(r"(?<![A-Za-z0-9_.])[-−]?\d[\d,]*(?:\.\d+)?")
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
