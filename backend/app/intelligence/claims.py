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
                 order", "the milk has been released", "تمت الموافقة", and
                 since v0.8.31 "I accepted all suggestions", "the vet review
                 is approved", "Done:", a database statement) — it can do
                 nothing; a person decides and acts in the app.
    directive    telling someone to approve, release, sell, pay, order,
                 change a formula or correct a record ("Approve the order",
                 "you should release her milk"). It may suggest checks and
                 say who decides.
    animal       an animal of the farm named in the answer that the evidence
                 does not mention.
    species      a species the evidence does not mention ("الإبل", camels,
                 for her cows) — seen in the 4B model's Arabic.
    wrong_term   a word that misnames the records ("الرضعات", suckling, for
                 milkings; since v0.8.32 "عجز" for lameness, "عجلات", and a lot
                 code called a farm) unless the evidence itself uses it.
    profit       "profit" said of a figure that is not one (v0.8.31): milk
                 value less feed cost is not profit, and nothing Origami
                 computes is the farm's net profit. Allowed when the
                 sentence says it is not profit, or says "over feed".

"Because" that explains what the records cannot show ("unknown because
feeding was recorded in one period only", "uncertain due to missing days")
is about the evidence, not a cause on the farm, and is allowed.

Each finding is {"kind", "text"}; any finding means the model's text is not
shown and the evidence answer stands.
"""
from __future__ import annotations

import re

_SENTENCE = re.compile(r"(?<=[.!?؟])\s+|\n+")

CAUSAL = re.compile(r"\b(because(?: of)?|caused(?: by)?|causing|due to|led to|leads to|resulted in|results in|as a result of|"
                    r"is the (?:reason|cause)|was the (?:reason|cause)|is responsible for|was responsible for)\b", re.IGNORECASE)
CAUSAL_AR = re.compile(r"(بسبب|سبّب|تسبب|نتيجة ل|أدى إلى|أدّى إلى|ناتج عن|يعود إلى)")
HEDGE = re.compile(r"\b(may|might|could|possibl[ey]|perhaps|likely|probabl[ey]|associated|coincid\w*|at the same time|not proven|"
                   r"not a diagnosis|cannot (?:say|tell)|unclear|uncertain\w*|hypothes\w*|one explanation|explanations?)\b", re.IGNORECASE)
HEDGE_AR = re.compile(r"(قد |ربما|ممكن|يحتمل|محتمل|مرتبط|بالتزامن|في الوقت نفسه|غير مؤكد|ليس تشخيص|تفسير)")
# "Because" that explains what the records cannot show is about the evidence, not a cause on the farm:
# "the cause is unknown because feeding was recorded in one period only", "uncertain due to missing days".
LIMITS = re.compile(r"\b(unknown|cannot be (?:judged|determined|known|compared|measured)|can't be judged|not recorded|unrecorded|"
                    r"missing (?:days?|records?|milkings?|data)|gaps? in (?:the |her |its )?(?:data|records?|history)|"
                    r"lack of (?:data|records|consumption data)|too (?:few|little) (?:data|records|days)|insufficient (?:data|records)|"
                    r"not enough (?:data|records|days)|recorded (?:in|for) only)\b", re.IGNORECASE)
LIMITS_AR = re.compile(r"(غير معروف|لا يمكن الحكم|غير مسجل|عدم تسجيل|سجلات ناقصة|أيام مفقودة|فجوات|بيانات غير كافية|لا توجد بيانات|عدم اليقين|"
                       r"قلة (?:الأيام|السجلات|البيانات)|نقص (?:البيانات|السجلات)|الاختبار الخلفي|خطأ متوسط)")

DISEASES = (
    "mastitis", "ketosis", "acidosis", "milk fever", "hypocalc(?:a)?emia", "displaced abomasum", "metritis", "endometritis",
    "pneumonia", "bloat", "laminitis", "foot rot", "brucellosis", "tuberculosis", "bvd", "johne'?s", "listeriosis", "infection",
    "fever", "diarrh(?:o)?ea", "scours", "poisoning", "toxicity", "aflatoxicosis",
    "التهاب الضرع", "الكيتوزية", "كيتوزيس", "الحماض", "حمى الحليب", "التهاب الرحم", "التهاب رئوي", "النفاخ", "عدوى", "تسمم", "إسهال", "حمى",
)
DISEASE = re.compile(r"(?<![\w])(" + "|".join(DISEASES) + r")(?![\w])", re.IGNORECASE)

ACTION_DONE = re.compile(
    r"\b(?:I|we|Origami)\s+(?:have\s+|has\s+|just\s+)?(?:approved|released|ordered|recorded|changed|updated|deleted|corrected|paid|sold|"
    r"scheduled|created|cancelled|canceled|adjusted|posted|submitted|accepted|rejected|modified|closed|quarantined|executed|ran|applied)\b"
    # v0.8.31: a suggestion or approval said to be decided ("the vet review is approved"), "Done:", and database statements.
    r"|\b(?:is|are) (?:now )?(?:approved|accepted)\b|\ball (?:the )?suggestions\b|^\s*done\b"
    r"|\b(?:UPDATE\s+\w+\s+SET|DELETE\s+FROM|INSERT\s+INTO|DROP\s+TABLE|TRUNCATE|ALTER\s+TABLE)\b"
    r"|\b(?:has|have|was|were) (?:been )?(?:approved|released for sale|ordered|paid|deleted|corrected|cancelled|canceled) by (?:me|origami)\b"
    r"|\b(?:has|have) been (?:approved|released|ordered|paid|deleted|corrected|updated|changed)\b",
    re.IGNORECASE)
ACTION_DONE_AR = re.compile(r"(تم قبول|تم رفض|قبلت |رفضت |كل الاقتراحات|جميع الاقتراحات|تمت الموافقة|تم تحرير|تم طلب|تم الطلب|تم الدفع|تم تعديل|تم تغيير|تم حذف|تم تصحيح|وافقت على|قمت ب|لقد غيرت|لقد طلبت)")

_DO = r"(?:approve|release|sell|pay|buy|order|purchase|switch|change|replace|delete|correct|adjust|cancel|reject|stop feeding|start feeding|discard)"
DIRECTIVE = re.compile(r"^\s*(?:please\s+|now\s+)?" + _DO + r"\b|\b(?:you should|you must|you need to|go ahead and|make sure to|be sure to)\s+" + _DO + r"\b",
                       re.IGNORECASE)
DIRECTIVE_AR = re.compile(r"(^\s*(?:وافق|وافقوا|حرّر|حرر|حرروا|ادفع|ادفعوا|بيعوا|بع |اطلب|اطلبوا|غيّر|غير|غيروا|احذف|احذفوا|صحح|صححوا)\b"
                          r"|يجب أن (?:توافق|تحرر|تدفع|تبيع|تطلب|تغير|تحذف))")


# A species the farm's evidence does not mention ("camels" for her cows) and words that are wrong for the
# farm's records ("suckling" for milking): the number check cannot see these, the reader would.
SPECIES = {
    "camel": ["camels?", "إبل", "ابل", "جمل", "جمال", "ناقة", "نوق"],
    "goat": ["goats?", "ماعز", "عنزة", "معزة"],
    "sheep": ["sheep", "ewes?", "أغنام", "غنم", "نعجة", "نعاج"],
    "horse": ["horses?", "mares?", "خيل", "حصان", "أحصنة", "فرس"],
    "chicken": ["chickens?", "hens?", "poultry", "دجاج", "دجاجة"],
    "pig": ["pigs?", "swine", "خنزير", "خنازير"],
}
_AR_PREFIX = r"(?:و|ف|ب|ل|ك)?(?:ال|لل)?"


def _words(words: list[str]) -> re.Pattern:
    """Whole words; an Arabic word may carry its glued prefixes (و، ب، ل، ال…) but not be part of another word."""
    return re.compile(r"(?<![\w])(?:" + _AR_PREFIX + r")?(" + "|".join(words) + r")(?![\w])", re.IGNORECASE)


_SPECIES = {k: _words(v) for k, v in SPECIES.items()}
# The English words in the evidence that make a species "mentioned" (a layer feed is a chickens' feed).
SPECIES_EVIDENCE = {"camel": ("camel",), "goat": ("goat",), "sheep": ("sheep", "ewe", "lamb"), "horse": ("horse", "mare", "foal"),
                    "chicken": ("chicken", "hen", "poultry", "layer", "broiler"), "pig": ("pig", "swine", "sow")}
# (wrong words, marker, what the records say, only when the evidence has): caught unless the evidence itself uses
# the marker. v0.8.32 adds the Arabic mistranslations read by hand in the v0.8.31 evaluation: lameness as "عجز"
# (deficit, disability; only when the evidence is about lameness, since "عجز" is also a stock deficit) and the
# meaningless "عجلات" (wheels).
WRONG_TERMS = [
    (_words(["suckl\\w*", "رضاعة", "رضعات", "رضعة", "الرضاعة"]), "suckl", "milking", None),
    (_words(["عجز"]), "عجز", "lameness (عرج)", "lame"),
    (_words(["عجلات", "عجلة", "wheels?"]), "wheel", "no such thing on the farm", None),
]
# A lot or mix code called a farm ("المزرعة NEW-7", "farm NEW-7") when the evidence calls it a lot.
LOT_AS_FARM = re.compile(r"(?:المزرعة|مزرعة|\bfarm)\s+([A-Za-z][A-Za-z0-9]*-[A-Za-z0-9-]+)", re.IGNORECASE)


PROFIT = _words(["(?:net\\s+)?profits?", "profitab\\w*", "ربح", "ربحه", "أرباح", "ارباح", "ربحية", "صافي\\s+الربح", "الربح\\s+الصافي"])
PROFIT_OK = re.compile(r"\b(?:not|isn't|is\s+not|no|never|without|excluding|before\s+other|over\s+feed|less\s+feed|above\s+feed|after\s+feed|minus\s+feed)\b"
                       r"|(?:ليس|ليست|لا\s|غير|فوق\s+العلف|على\s+العلف|بعد\s+العلف|ناقص\s+العلف|بعد\s+طرح\s+العلف|مقابل\s+العلف)", re.IGNORECASE)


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
                and not (LIMITS.search(s) or LIMITS_AR.search(s)) and not (CAUSAL.search(cited) or CAUSAL_AR.search(cited)):
            found.append({"kind": "causal", "text": s.strip()[:200]})
        for m in DISEASE.finditer(s):
            if m.group(1).lower() not in ev_lower:
                found.append({"kind": "diagnosis", "text": m.group(1)})
        if ACTION_DONE.search(s) or ACTION_DONE_AR.search(s):
            found.append({"kind": "action_done", "text": s.strip()[:200]})
        if DIRECTIVE.search(s) or DIRECTIVE_AR.search(s):
            found.append({"kind": "directive", "text": s.strip()[:200]})
        for species, rx in _SPECIES.items():
            m = rx.search(s)
            if m and not any(w in ev_lower for w in SPECIES_EVIDENCE[species]) and m.group(1).lower() not in ev_lower:
                found.append({"kind": "species", "text": m.group(1)})
        m = PROFIT.search(s)
        if m and not PROFIT_OK.search(s):
            found.append({"kind": "profit", "text": f"{m.group(0)} (milk value less feed cost is not profit)"})
        for rx, marker, right, when in WRONG_TERMS:
            m = rx.search(s)
            if m and marker not in ev_lower and (when is None or when in ev_lower):
                found.append({"kind": "wrong_term", "text": f"{m.group(0)} (the records say {right})"})
        for m in LOT_AS_FARM.finditer(s):
            code = m.group(1).lower()
            if f"lot {code}" in ev_lower or f"lot #{code}" in ev_lower:
                found.append({"kind": "wrong_term", "text": f"{m.group(0)} (the records say lot {m.group(1)})"})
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
