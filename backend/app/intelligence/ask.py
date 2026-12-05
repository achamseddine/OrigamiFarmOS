"""Ask Origami: a question → evidence → an answer the farm can check.

    1. route     words of the question (English, Arabic) and the screen it
                 came from choose which evidence to gather; a named cow is
                 found among the farm's animals. No model is involved, so
                 routing cannot be talked into reading something else.
    2. gather    the insights for those topics, each only when the person
                 may view its module — the same rules as the screens
    3. answer    at once, from the evidence alone (every number is the
                 services' own)
    4. explain   when a model is configured, in the background: it is given
                 the facts and asked to word them. Its text is kept only
                 when every number in it is found in the evidence and it
                 names no dose or prescription; otherwise the evidence
                 answer stands and the reason is recorded.

A question about treating an animal is answered by the rule, not the model:
Origami does not prescribe; the vet-approved protocols and the vet do.
"""
from __future__ import annotations

import re
import time

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core import permissions as perms
from app.domain import health_models as hm
from app.domain import intelligence_models as im
from app.domain import models
from app.intelligence import evidence as ev
from app.intelligence import feed as feed_intel
from app.intelligence import llm
from app.intelligence import milk as milk_intel
from app.intelligence import claims as claims_check
from app.intelligence import dairy as dairy_intel
from app.intelligence import health as health_intel
from app.intelligence import herd as herd_intel
from app.intelligence.readonly import audit_only, read_only_session
from app.intelligence.verify import verify
from app.repositories.base import ensure_utc, now, write_audit_log

MAX_QUESTION = 500
AUDIT_TYPES = (im.AiInteraction, models.AuditLog)
_AR = re.compile(r"[؀-ۿ]")

TOPICS = {
    "milk": ("milk", "litre", "liter", "yield", "production", "produce", "milking", "tank", "drop", "forecast",
             "حليب", "حليبها", "الحليب", "انتاج", "إنتاج", "ليتر", "حلب", "الخزان"),
    "feed": ("feed", "mix", "ration", "formula", "concentrate", "silage", "ingredient", "supplier", "cost", "efficien", "fed",
             "علف", "العلف", "خلطة", "الخلطة", "عليقة", "مورد", "كلفة", "تكلفة", "أكل", "اكل"),
    "dairy": ("margin", "profit", "per litre", "per liter", "price", "supplier", "cheaper", "cheapest", "economics", "worth",
              "ربح", "الربح", "هامش", "سعر", "أسعار", "اسعار", "أرخص", "ارخص", "مربح", "كلفة اللتر"),
    "stock": ("stock", "inventory", "run out", "running out", "short", "order", "buy", "purchase", "left",
              "مخزون", "المخزون", "يخلص", "نقص", "شراء", "نشتري", "طلبية", "باقي", "مشتريات"),
    "crops": ("crop", "greenhouse", "harvest", "field", "irrigat", "water", "fertili", "planting", "cycle", "per m2", "per m²", "tomato",
              "cucumber", "زرع", "زراعة", "الزراعة", "محصول", "المحصول", "خيمة", "الخيم", "بيت بلاستيك", "سقاية", "ري ", "مي ", "سماد", "حصاد", "قطاف"),
    "finance": ("profit", "margin", "expense", "spending", "spend", "revenue", "income", "money", "finance", "net ", "loss",
                "ربح", "الربح", "أرباح", "هامش", "مصاريف", "مصروف", "دخل", "إيرادات", "ايرادات", "خسارة", "مالية", "الشهر"),
    "trace": (" lot", "lot ", "trace", "exposed", "recall", "contaminat", "aflatoxin", "who ate", "دفعة", "لوط", "تتبع", "مين أكل", "مين اكل", "سموم"),
}
TREATMENT = re.compile(r"\b(dose|dosage|prescri\w*|inject\w*|antibiotic\w*|medicat\w*|medicin\w*|drug\w*|treat(ment)? (her|him|it|them )?with|what should i give)\b"
                       r"|جرعة|دوا|دواء|ادوية|أدوية|مضاد|حيوي|إبرة|ابرة|حقنة|عالج|نعطيها|شو نعطي", re.IGNORECASE)
DOSE_IN_ANSWER = re.compile(r"\d+(\.\d+)?\s?(mg|ml|mL|cc|IU|g/kg|mg/kg|ml/kg)\b", re.IGNORECASE)


def language_of(question: str, requested: str | None) -> str:
    if requested in ("en", "ar"):
        return requested
    return "ar" if _AR.search(question or "") else "en"


def _animals_named(db: Session, farm_id: str, question: str) -> list[models.Animal]:
    q = f" {question.lower()} "
    out = []
    for a in db.scalars(select(models.Animal).where(models.Animal.farm_id == farm_id, models.Animal.lifecycle_status == "active")):
        for label in (a.name, a.tag):
            # Arabic glues prefixes to a name ("لـLuna", "وBella"): only a Latin letter or digit next to it makes it another word.
            if label and len(label) >= 2 and re.search(rf"(?<![A-Za-z0-9_]){re.escape(label.lower())}(?![A-Za-z0-9_])", q):
                out.append(a)
                break
    return out[:3]


def route(db: Session, farm_id: str, question: str, context_type: str | None, context_id: str | None) -> dict:
    text = question.lower()
    topics = [t for t, words in TOPICS.items() if any(w in text for w in words)]
    animals = []
    if context_type == "animal" and context_id:
        a = db.get(models.Animal, context_id)
        if a is not None and a.farm_id == farm_id:
            animals.append(a)
    for a in _animals_named(db, farm_id, question):
        if a not in animals:
            animals.append(a)
    if context_type in ("milk", "feed", "dairy", "crops", "finance", "stock") and context_type not in topics:
        topics.append(context_type)
    if not topics and not animals:
        topics = ["milk", "stock"]  # a general question: the herd's milk and what is running short
    return {"topics": topics, "animals": animals, "treatment": bool(TREATMENT.search(question))}


def _can(perm_map: dict, module: str) -> bool:
    return bool((perm_map.get(module) or {}).get(perms.VIEW))


def health_facts(db: Session, animal: models.Animal) -> list[ev.Fact]:
    facts = []
    cases = list(db.scalars(select(hm.HealthCase).where(hm.HealthCase.animal_id == animal.id, hm.HealthCase.status.in_(("open", "monitoring", "in_treatment")))))
    for c in cases:
        facts.append(ev.Fact(f"Open health case {c.case_code} ({c.primary_problem_code or 'problem not recorded'}) since {ensure_utc(c.opened_at).date().isoformat()}.",
                             kind="health", records=[{"type": "health_case", "id": c.id}]))
    if animal.withdrawal_until and ensure_utc(animal.withdrawal_until) > now():
        facts.append(ev.Fact(f"Under withdrawal until {ensure_utc(animal.withdrawal_until).date().isoformat()}"
                             + (f" ({animal.withdrawal_reason})" if animal.withdrawal_reason else "") + ": her milk is kept out of the tank.",
                             kind="safety", records=[{"type": "animal", "id": animal.id}]))
    if not facts:
        facts.append(ev.Fact(f"No open health case or withdrawal for {animal.name}.", kind="health", records=[{"type": "animal", "id": animal.id}]))
    return facts


def _farm_wide(db: Session, farm_id: str, perm_map: dict, topics: list[str], withheld: list[str]) -> list[ev.Insight]:
    """Track B (v0.8.32): crops, buying, money and the chains across them, each behind its own module."""
    from app.intelligence import chains, crops, money, supply

    out: list[ev.Insight] = []
    if "crops" in topics:
        if _can(perm_map, perms.AGRICULTURE):
            out += crops.insights(db, farm_id)
        else:
            withheld.append("agriculture")
    kinds = tuple(k for k, ok in (("feed", _can(perm_map, perms.FEED_NUTRITION)), ("medicine", _can(perm_map, perms.ANIMAL_HEALTH)),
                                  ("input", _can(perm_map, perms.INVENTORY) or _can(perm_map, perms.AGRICULTURE))) if ok)
    if "stock" in topics and kinds:
        rows = supply.rows(db, farm_id, kinds)
        out += supply.insights(db, farm_id, kinds, rows) + chains.consumption_insights(db, farm_id, rows)
    if "finance" in topics:
        if _can(perm_map, perms.FINANCE):
            out += money.insights(db, farm_id)
        else:
            withheld.append("finance")
    feed, milk = _can(perm_map, perms.FEED_NUTRITION), _can(perm_map, perms.MILK_PRODUCTION)
    if "trace" in topics:
        if feed:
            out += chains.lot_insights(db, farm_id, milk=milk)
        else:
            withheld.append("feed")
    if ("finance" in topics or "dairy" in topics) and feed and milk:
        out += chains.price_insights(db, farm_id)
    return out


def gather(db: Session, farm_id: str, perm_map: dict, routed: dict) -> tuple[list[ev.Insight], list[str]]:
    out: list[ev.Insight] = []
    withheld: list[str] = []
    for a in routed["animals"]:
        if not _can(perm_map, perms.ANIMALS):
            withheld.append("animals")
            continue
        if _can(perm_map, perms.MILK_PRODUCTION):
            out += milk_intel.cow_insights(db, a)
        else:
            withheld.append("milk production")
        extra = []
        if _can(perm_map, perms.FEED_NUTRITION):
            f = feed_intel.animal_feed_fact(db, a)
            if f:
                extra.append(f)
        if _can(perm_map, perms.ANIMAL_HEALTH):
            extra += health_facts(db, a)
            if _can(perm_map, perms.MILK_PRODUCTION):
                w = health_intel.cow_warning(db, a)  # B2: observation / anomaly / possible explanation / confirmed finding
                if w is not None:
                    out.append(w)
        if extra:
            out.append(ev.Insight(key=f"animal.{a.id}.context", domain="animal", subject={"type": "animal", "id": a.id},
                                  title=f"{a.name}: feed and health records", summary="What her records show besides milk.", facts=extra,
                                  uncertainty=ev.uncertainty("low", ["Read directly from her records."]), method="records", generated_at=now()))
    topics = routed["topics"]
    if "milk" in topics and not routed["animals"]:
        if _can(perm_map, perms.MILK_PRODUCTION):
            out += milk_intel.herd_insights(db, farm_id)
            if _can(perm_map, perms.FEED_NUTRITION):
                out += herd_intel.investigation(db, farm_id)  # B3: one investigation when several animals fall together
        else:
            withheld.append("milk production")
    if "feed" in topics or "stock" in topics:
        if _can(perm_map, perms.FEED_NUTRITION):
            if "stock" in topics:
                out += feed_intel.stock_insights(db, farm_id)
            if "feed" in topics:
                out += feed_intel.mix_insights(db, farm_id) + feed_intel.economics_insights(db, farm_id)
        else:
            withheld.append("feed")
    if "dairy" in topics:
        if _can(perm_map, perms.MILK_PRODUCTION) and _can(perm_map, perms.FEED_NUTRITION):
            out += dairy_intel.insights(db, farm_id)
        else:
            withheld.append("milk against feed")
    out += _farm_wide(db, farm_id, perm_map, topics, withheld)
    return verify(db, farm_id, out), sorted(set(withheld))


def flatten(insights: list[dict]) -> list[dict]:
    """Every fact numbered E1… across the insights, with its insight."""
    out, i = [], 0
    for ins in insights:
        for f in ins["facts"]:
            i += 1
            out.append({"eid": f"E{i}", "insight": ins["title"], **f})
    return out


def evidence_answer(insights: list[dict], language: str, withheld: list[str]) -> str:
    if not insights:
        base = "Origami found no records to answer this." if language == "en" else "ما لقى Origami سجلات بتجاوب عهالسؤال."
    else:
        lines = [("From the farm's records:" if language == "en" else "من سجلات المزرعة (الأرقام كما هي في السجلات):")]
        for ins in insights[:6]:
            ar = (ins.get("i18n") or {}).get("ar") or {}
            title, summary = (ar.get("title") or ins["title"], ar.get("summary") or ins["summary"]) if language == "ar" else (ins["title"], ins["summary"])
            lines.append(f"• {title} — {summary}")
        base = "\n".join(lines)
    if withheld:
        base += ("\n(Not included — you do not have access to: " if language == "en" else "\n(ما انضاف — ما عندك صلاحية على: ") + ", ".join(withheld) + ")"
    return base


POLICY_EN = ("Origami does not choose a medicine, a dose or a route. Follow the farm's veterinarian-approved protocol for this case "
             "(Health → Emergency protocols), or call the vet. Below is what the records show about her.")
POLICY_AR = ("Origami ما بيختار دوا ولا جرعة ولا طريقة إعطاء. اتبعوا بروتوكول البيطري المعتمد بالمزرعة (الصحة ← بروتوكولات الطوارئ) أو اتصلوا بالبيطري. "
             "هيدا اللي بتبيّنو السجلات عنها.")

SYSTEM = """You are Origami, the farm management assistant of a dairy and mixed farm. You answer the farm manager.
Rules — follow every one:
1. Use ONLY the facts given. Do not add knowledge, numbers or events that are not in them.
2. Do not calculate. Copy every number exactly as it is written in a fact. Never write a number that is not in the facts.
3. Cite the fact ids you use in square brackets, like [E2].
4. If the facts do not answer the question, say what is missing and which record would answer it.
5. Never diagnose a disease, never name a medicine, dose or route, never tell anyone to change a formula, approve an order, release milk or spend money. You may suggest checks and who should decide.
6. Say plainly when something is uncertain or incomplete, using the uncertainty and completeness given.
7. Start with the direct answer and its main figures, then what is uncertain or missing.
8. Keep animal, feed and product names exactly as written in the facts.
9. Answer in {language}. Be short: at most 120 words, plain sentences, no headings."""


def _prompt(question: str, facts: list[dict], insights: list[dict]) -> str:
    lines = [f"Question: {question}", "", "Facts:"]
    for f in facts[:40]:
        lines.append(f"[{f['eid']}] ({f['insight']}) {f['statement']}")
    lines.append("")
    lines.append("Uncertainty and completeness:")
    for ins in insights[:8]:
        u = ins.get("uncertainty") or {}
        c = ins.get("completeness") or {}
        lines.append(f"- {ins['title']}: uncertainty {u.get('level', 'unknown')} ({'; '.join(u.get('reasons', [])[:2])}); {c.get('note', '')}")
    return "\n".join(lines)


_SENTENCE_END = re.compile(r"(?<=[.!?؟])\s+|\n+")  # not inside 3.9
_CITE = re.compile(r"E(\d+)(?:\s*[-–]\s*E?(\d+))?")


def _cited(sentence: str) -> set[str]:
    out = set()
    for a, b in _CITE.findall(sentence):
        lo, hi = int(a), int(b or a)
        out.update(f"E{i}" for i in range(lo, min(hi, lo + 60) + 1))
    return out


def validate(answer: str, facts: list[dict], insights: list[dict], farm_animals: dict[str, str] | None = None) -> dict:
    """Every number the model wrote must be found in the evidence — and in a
    sentence that cites facts, in those facts (or their insight's wording):
    a sum the model worked out itself rarely matches what it cites, even
    when the same digits happen to appear elsewhere."""
    by_title = {i["title"]: i for i in insights}

    def context(ins: dict | None) -> list[str]:
        if not ins:
            return []
        return [ins["title"], ins["summary"], *(ins.get("uncertainty") or {}).get("reasons", []), (ins.get("completeness") or {}).get("note", ""),
                *ins.get("assumptions", [])]

    texts = [f["statement"] for f in facts] + [t for i in insights for t in context(i)]
    allowed = ev.evidence_numbers(texts, [f.get("value") for f in facts])
    by_eid = {f["eid"]: f for f in facts}
    bad: list[str] = []
    for sentence in (x for x in _SENTENCE_END.split(answer) if x and x.strip()):
        cited = [by_eid[c] for c in _cited(sentence) if c in by_eid]
        if cited:
            local = ev.evidence_numbers([f["statement"] for f in cited] + [t for f in cited for t in context(by_title.get(f["insight"]))],
                                        [f.get("value") for f in cited])
            bad += ev.ungrounded_numbers(sentence, local)
        else:
            bad += ev.ungrounded_numbers(sentence, allowed)
    bad = list(dict.fromkeys(bad))
    dose = [m.group(0) for m in DOSE_IN_ANSWER.finditer(answer)]
    cited_all = sorted(_cited(answer), key=lambda e: int(e[1:]))
    known = {f["eid"] for f in facts}
    unknown = [c for c in cited_all if c not in known]
    unsupported = claims_check.check(
        answer, evidence_texts=texts,
        cited_texts_for=lambda s: [by_eid[c]["statement"] for c in _cited(s) if c in by_eid],
        farm_animals=farm_animals)
    return {"ungrounded_numbers": bad, "dose_mentions": dose, "citations": cited_all, "unknown_citations": unknown,
            "unsupported_claims": unsupported, "passed": not bad and not dose and not unknown and not unsupported}


def create(db: Session, user: models.User, perm_map: dict, *, question: str, language: str | None, context_type: str | None,
           context_id: str | None, client_ref: str | None) -> tuple[im.AiInteraction, bool]:
    question = (question or "").strip()[:MAX_QUESTION]
    if client_ref:
        same = db.scalar(select(im.AiInteraction).where(im.AiInteraction.farm_id == user.farm_id, im.AiInteraction.user_id == user.id,
                                                        im.AiInteraction.client_ref == client_ref))
        if same is not None:
            return same, False
    lang = language_of(question, language)
    # Routing and evidence are read in a session that cannot write (readonly.py); only the question's own audit row is written below.
    with read_only_session(db.get_bind()) as ro:
        routed = route(ro, user.farm_id, question, context_type, context_id)
        insights, withheld = gather(ro, user.farm_id, perm_map, routed)
        dicts = [i.to_dict() for i in insights]
        routed = {**routed, "animals": [a.id for a in routed["animals"]]}
    audit_only(db, AUDIT_TYPES)
    answer = evidence_answer(dicts, lang, withheld)
    status = "evidence_only"
    if routed["treatment"]:
        answer = (POLICY_EN if lang == "en" else POLICY_AR) + "\n\n" + answer
        status = "refused"
    p = llm.provider()
    row = im.AiInteraction(farm_id=user.farm_id, user_id=user.id, question=question, language=lang, context_type=context_type,
                           context_id=context_id, intents={"topics": routed["topics"], "animals": routed["animals"],
                                                           "treatment": routed["treatment"], "withheld": withheld},
                           evidence=dicts, evidence_answer=answer, status=status, provider=p.name, model=p.model,
                           validation={}, client_ref=client_ref)
    if status != "refused" and dicts and p.name != "none":
        row.status = "explaining"
    db.add(row)
    db.flush()
    write_audit_log(db, farm_id=user.farm_id, user_id=user.id, action="ai_question_asked", entity_type="ai_interaction", entity_id=row.id,
                    module_code=perms.AI_INTELLIGENCE, summary=f"Asked Origami: {question[:120]}")
    return row, True


def explain(session_factory: sessionmaker, interaction_id: str) -> None:
    """The model's narrative, in the background; never raises."""
    db = session_factory()
    audit_only(db, AUDIT_TYPES)  # the model's text is stored on its question; nothing else can be written here
    try:
        row = db.get(im.AiInteraction, interaction_id)
        if row is None or row.status != "explaining":
            return
        facts = flatten(row.evidence)
        p = llm.provider()
        started = time.monotonic()
        try:
            res = p.generate(SYSTEM.format(language="simple Modern Standard Arabic" if row.language == "ar" else "English"), _prompt(row.question, facts, row.evidence))
        except llm.LLMError as exc:
            row.status, row.error = "fallback", str(exc)
            row.latency_ms = int((time.monotonic() - started) * 1000)
        else:
            animals = {}
            for name, tag in db.execute(select(models.Animal.name, models.Animal.tag).where(models.Animal.farm_id == row.farm_id)).all():
                for k in (name, tag):
                    if k:
                        animals[k.lower()] = name
            check = validate(res.text, facts, row.evidence, animals)
            row.validation = check
            row.model, row.latency_ms = res.model, res.duration_ms
            row.prompt_tokens, row.completion_tokens = res.prompt_tokens, res.completion_tokens
            if check["passed"]:
                row.answer, row.status = res.text, "answered"
            else:
                row.status = "fallback"
                row.error = "The model's text was not used: " + "; ".join(
                    ([f"numbers not in the evidence: {', '.join(check['ungrounded_numbers'][:6])}"] if check["ungrounded_numbers"] else [])
                    + ([f"dose wording: {', '.join(check['dose_mentions'][:3])}"] if check["dose_mentions"] else [])
                    + ([f"unknown citations: {', '.join(check['unknown_citations'][:3])}"] if check["unknown_citations"] else [])
                    + ([f"unsupported claims: {', '.join(c['kind'] + ' (' + c['text'][:60] + ')' for c in check['unsupported_claims'][:3])}"]
                       if check["unsupported_claims"] else []))
                row.validation = {**check, "rejected_text": res.text[:4000]}
        row.answered_at = now()
        db.commit()
    except Exception as exc:  # noqa: BLE001 - a background narrative never takes the server down
        db.rollback()
        try:
            row = db.get(im.AiInteraction, interaction_id)
            if row is not None and row.status == "explaining":
                row.status, row.error, row.answered_at = "fallback", f"Internal error: {exc.__class__.__name__}", now()
                db.commit()
        except Exception:  # noqa: BLE001
            db.rollback()
    finally:
        db.close()


def to_dict(row: im.AiInteraction, *, include_rejected: bool = False) -> dict:
    v = dict(row.validation or {})
    if not include_rejected:
        v.pop("rejected_text", None)
    return {"id": row.id, "question": row.question, "language": row.language, "context_type": row.context_type, "context_id": row.context_id,
            "status": row.status, "answer": row.answer, "evidence_answer": row.evidence_answer, "answer_source": "model" if row.status == "answered" else "evidence",
            # v0.8.32: in Arabic the fixed, verified wording comes first and the model's wording is secondary,
            # even when it passed every check (docs/evaluations/AI-EVALUATION-v0.8.31.md).
            "primary": "model" if row.status == "answered" and row.language != "ar" else "evidence",
            "evidence": row.evidence, "facts": flatten(row.evidence), "intents": row.intents, "provider": row.provider, "model": row.model,
            "validation": v, "error": row.error, "latency_ms": row.latency_ms, "prompt_tokens": row.prompt_tokens,
            "completion_tokens": row.completion_tokens, "client_ref": row.client_ref,
            "created_at": ensure_utc(row.created_at).isoformat(), "answered_at": ensure_utc(row.answered_at).isoformat() if row.answered_at else None}
