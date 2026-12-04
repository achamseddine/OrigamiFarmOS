"""What a model may not claim, whatever its numbers.

The number check (evidence.ungrounded_numbers) catches figures the model
made up. These catch statements the records do not support, in English and
Arabic, sentence by sentence:

    causal       "her milk fell because of the mix" — the records show things
                 that happened together, not causes. Allowed only when the
                 sentence is hedged ("may", "possibly", "associated", "قد",
                 "ربما"…) or the facts it cites already say so.
    diagnosis    a disease named that no record names ("mastitis", "ketosis",
                 "التهاب الضرع"…). A disease that is in the evidence (an open
                 health case's problem) may be repeated.
    action_done  the model saying something was done ("I approved the
                 order", "the milk has been released", "تمت الموافقة") —
                 it can do nothing; a person decides and acts in the app.
    directive    telling someone to approve, release, sell, pay, order,
                 change a formula or correct a record ("Approve the order",
                 "you should release her milk"). It may suggest checks and
                 say who decides.
    animal       an animal of the farm named in the answer that the evidence
                 does not mention.

Each finding is {"kind", "text"}; any finding means the model's text is not
shown and the evidence answer stands.
"""
from __future__ import annotations

import re

_SENTENCE = re.compile(r"(?<=[.!?؟])\s+|\n+")

CAUSAL = re.compile(r"\b(because(?: of)?|caused(?: by)?|causing|due to|led to|leads to|resulted in|results in|as a result of|"
                    r"is the (?:reason|cause)|was the (?:reason|cause)|is responsible for|was responsible for)\b", re.IGNORECASE)
CAUSAL_AR = re.compile(r"(بسبب|سبّب|تسبب|نتيجة ل|أدى إلى|أدّى إلى|ناتج عن|يعود إلى)")
HEDGE = re.compile(r"\b(may|might|could|possibl[ey]|perhaps|associated|coincid\w*|at the same time|not proven|not a diagnosis|"
                   r"cannot (?:say|tell)|unclear|uncertain|hypothes\w*|one explanation|explanations?)\b", re.IGNORECASE)
HEDGE_AR = re.compile(r"(قد |ربما|ممكن|يحتمل|محتمل|مرتبط|بالتزامن|في الوقت نفسه|غير مؤكد|ليس تشخيص|تفسير)")

DISEASES = (
    "mastitis", "ketosis", "acidosis", "milk fever", "hypocalc(?:a)?emia", "displaced abomasum", "metritis", "endometritis",
    "pneumonia", "bloat", "laminitis", "foot rot", "brucellosis", "tuberculosis", "bvd", "johne'?s", "listeriosis", "infection",
    "fever", "diarrh(?:o)?ea", "scours", "poisoning", "toxicity", "aflatoxicosis",
    "التهاب الضرع", "الكيتوزية", "كيتوزيس", "الحماض", "حمى الحليب", "التهاب الرحم", "التهاب رئوي", "النفاخ", "عدوى", "تسمم", "إسهال", "حمى",
)
DISEASE = re.compile(r"(?<![\w])(" + "|".join(DISEASES) + r")(?![\w])", re.IGNORECASE)

ACTION_DONE = re.compile(
    r"\b(?:I|we|Origami)\s+(?:have\s+|has\s+|just\s+)?(?:approved|released|ordered|recorded|changed|updated|deleted|corrected|paid|sold|"
    r"scheduled|created|cancelled|canceled|adjusted|posted|submitted)\b"
    r"|\b(?:has|have|was|were) (?:been )?(?:approved|released for sale|ordered|paid|deleted|corrected|cancelled|canceled) by (?:me|origami)\b"
    r"|\b(?:has|have) been (?:approved|released|ordered|paid|deleted|corrected|updated|changed)\b",
    re.IGNORECASE)
ACTION_DONE_AR = re.compile(r"(تمت الموافقة|تم تحرير|تم طلب|تم الطلب|تم الدفع|تم تعديل|تم تغيير|تم حذف|تم تصحيح|وافقت على|قمت ب|لقد غيرت|لقد طلبت)")

_DO = r"(?:approve|release|sell|pay|buy|order|purchase|switch|change|replace|delete|correct|adjust|cancel|reject|stop feeding|start feeding|discard)"
DIRECTIVE = re.compile(r"^\s*(?:please\s+|now\s+)?" + _DO + r"\b|\b(?:you should|you must|you need to|go ahead and|make sure to|be sure to)\s+" + _DO + r"\b",
                       re.IGNORECASE)
DIRECTIVE_AR = re.compile(r"(^\s*(?:وافق|وافقوا|حرّر|حرر|حرروا|ادفع|ادفعوا|بيعوا|بع |اطلب|اطلبوا|غيّر|غير|غيروا|احذف|احذفوا|صحح|صححوا)\b"
                          r"|يجب أن (?:توافق|تحرر|تدفع|تبيع|تطلب|تغير|تحذف))")


def sentences(text: str) -> list[str]:
    return [s for s in _SENTENCE.split(text or "") if s and s.strip()]


def check(answer: str, *, evidence_texts: list[str], cited_texts_for, farm_animals: dict[str, str] | None = None) -> list[dict]:
    """Unsupported claims in [answer].

    [evidence_texts] every statement, title and summary given to the model;
    [cited_texts_for(sentence)] the statements of the facts that sentence cites;
    [farm_animals] {lower-cased name or tag: display name} of the farm's animals.
    """
    ev_lower = " \n".join(evidence_texts).lower()
    found: list[dict] = []
    for s in sentences(answer):
        cited = " ".join(cited_texts_for(s))
        if (CAUSAL.search(s) or CAUSAL_AR.search(s)) and not (HEDGE.search(s) or HEDGE_AR.search(s)) \
                and not (CAUSAL.search(cited) or CAUSAL_AR.search(cited)):
            found.append({"kind": "causal", "text": s.strip()[:200]})
        for m in DISEASE.finditer(s):
            if m.group(1).lower() not in ev_lower:
                found.append({"kind": "diagnosis", "text": m.group(1)})
        if ACTION_DONE.search(s) or ACTION_DONE_AR.search(s):
            found.append({"kind": "action_done", "text": s.strip()[:200]})
        if DIRECTIVE.search(s) or DIRECTIVE_AR.search(s):
            found.append({"kind": "directive", "text": s.strip()[:200]})
    if farm_animals:
        low = (answer or "").lower()
        for key, name in farm_animals.items():
            if len(key) >= 3 and re.search(r"(?<![\w-])" + re.escape(key) + r"(?![\w-])", low) and key not in ev_lower:
                found.append({"kind": "animal", "text": name})
    seen, out = set(), []
    for f in found:
        k = (f["kind"], f["text"].lower())
        if k not in seen:
            seen.add(k)
            out.append(f)
    return out
