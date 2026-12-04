"""Origami Intelligence, first slice: Ask Origami and the milk/feed context.

    Luna gave 24 L a day for two weeks, then 16 L → asked "why did Luna's milk
    drop?" the answer comes at once from her records (the drop, its
    explanations, the forecast), each fact with its records
    → a model's wording is kept only when every number in it is in the
      evidence; a model that computes its own percentage is not shown, the
      evidence answer stands and the rejected text is kept for the manager
    → the model down: the evidence answer, the reason recorded
    → a question about a dose is answered by the rule, the model not asked
    → the same question sent twice (an offline replay) is one
    → a worker without milk rights is told what was left out; the workspace
      is the manager's; a worker's context panel shows what to do, not the
      evidence; another farm cannot read the farm's questions or animals
    → every question is in the audit log
"""
from __future__ import annotations

import re

import pytest
from sqlalchemy import delete, func, select

from app.domain import intelligence_models as im
from app.domain import models
from app.intelligence import evidence as ev
from app.intelligence import llm
from tests.conftest import auth_headers
from tests.test_milk_investigation import LUNA, _fresh, _milk

API = "/api/v1"
WORKER = "karim.worker@origami.farm"


class FakeProvider(llm.Provider):
    name = "fake"
    model = "fake-1"

    def __init__(self, reply=None, error: str | None = None):
        self.reply, self.error, self.calls = reply, error, []

    def status(self) -> dict:
        return {"provider": self.name, "model": self.model, "available": self.error is None}

    def generate(self, system, user, *, max_tokens=400, temperature=0.1):
        self.calls.append((system, user))
        if self.error:
            raise llm.LLMError(self.error)
        text = self.reply(user) if callable(self.reply) else self.reply
        return llm.LLMResult(text=text, model=self.model, prompt_tokens=100, completion_tokens=20, duration_ms=5, load_ms=0, raw={})


@pytest.fixture(autouse=True)
def _no_model():
    llm.set_provider(llm.DisabledProvider())
    yield
    llm.set_provider(None)


def _drop(db):
    _fresh(db, LUNA)
    _milk(db, LUNA, {d: (12.0, 12.0) for d in range(4, 18)} | {d: (8.0, 8.0) for d in range(1, 4)})


def _ask(client, question, email="rami@origami.farm", **extra):
    r = client.post(f"{API}/intelligence/ask", headers=auth_headers(client, email), json={"question": question, **extra})
    assert r.status_code == 201, r.text
    return r.json()


def _get(client, iid, email="rami@origami.farm"):
    return client.get(f"{API}/intelligence/ask/{iid}", headers=auth_headers(client, email))


def _quote_first_fact(prompt: str) -> str:
    line = next(l for l in prompt.splitlines() if l.startswith("[E1]"))
    return "Her records show: " + line.split(") ", 1)[1] + " [E1]"


def test_the_evidence_answer_comes_at_once_with_its_records(client, db_session):
    db, _ = db_session
    _drop(db)
    a = _ask(client, "Why did Luna's milk drop?")
    assert a["status"] == "evidence_only" and a["answer"] is None and a["answer_source"] == "evidence"
    assert a["intents"]["animals"] == [LUNA] and a["language"] == "en"
    assert "From the farm's records" in a["evidence_answer"]
    titles = [i["title"] for i in a["evidence"]]
    assert any("Luna" in t for t in titles)
    for ins in a["evidence"]:
        assert ins["generated_at"] and ins["uncertainty"]["level"] in ("low", "moderate", "high")
        assert "confidence" not in ins  # no made-up numeric confidence
    assert all(f["eid"].startswith("E") for f in a["facts"])
    assert any(f["records"] for f in a["facts"])  # facts point at their records
    # The drop is the service's own number: 24 → 16 L a day.
    assert any("16" in f["statement"] for f in a["facts"]), [f["statement"] for f in a["facts"]]
    db.expire_all()
    log = db.scalar(select(models.AuditLog).where(models.AuditLog.entity_id == a["id"]))
    assert log is not None and log.action == "ai_question_asked" and "Luna" in log.summary


def test_a_grounded_narrative_is_kept(client, db_session):
    db, _ = db_session
    _drop(db)
    fake = FakeProvider(reply=_quote_first_fact)
    llm.set_provider(fake)
    a = _ask(client, "Why did Luna's milk drop?")
    assert a["status"] == "explaining"  # the narrative follows in the background
    assert len(fake.calls) == 1
    system, prompt = fake.calls[0]
    assert "Copy every number exactly" in system and "Never diagnose" in system
    assert "[E1]" in prompt and "Question: Why did Luna's milk drop?" in prompt
    done = _get(client, a["id"]).json()
    assert done["status"] == "answered" and done["answer_source"] == "model", done
    assert done["answer"].endswith("[E1]") and done["validation"]["passed"] is True
    assert done["model"] == "fake-1" and done["completion_tokens"] == 20


def test_a_number_the_model_computed_itself_is_not_shown(client, db_session):
    db, _ = db_session
    _drop(db)
    llm.set_provider(FakeProvider(reply="Luna's milk fell by 49.8% [E1], probably mastitis."))
    a = _ask(client, "Why did Luna's milk drop?")
    done = _get(client, a["id"]).json()
    assert done["status"] == "fallback" and done["answer"] is None and done["answer_source"] == "evidence"
    assert "49.8" in done["error"] and done["validation"]["ungrounded_numbers"] == ["49.8"]
    assert done["validation"]["rejected_text"].startswith("Luna's milk fell")  # kept for the manager to see
    assert done["evidence_answer"] == a["evidence_answer"]


def test_a_dose_in_the_models_text_is_not_shown(client, db_session):
    db, _ = db_session
    _drop(db)
    llm.set_provider(FakeProvider(reply=lambda p: _quote_first_fact(p) + " Give her 10 ml oxytetracycline."))
    a = _ask(client, "How is Luna doing?")
    done = _get(client, a["id"]).json()
    assert done["status"] == "fallback" and "dose wording" in done["error"]


def test_the_model_down_leaves_the_evidence_answer(client, db_session):
    db, _ = db_session
    _drop(db)
    llm.set_provider(FakeProvider(error="Ollama not reachable at http://127.0.0.1:11434"))
    a = _ask(client, "Why did Luna's milk drop?")
    done = _get(client, a["id"]).json()
    assert done["status"] == "fallback" and "not reachable" in done["error"]
    assert done["evidence_answer"] and done["answer"] is None
    status = client.get(f"{API}/intelligence/status", headers=auth_headers(client)).json()
    assert status["available"] is False and status["mode"] == "evidence_only"


@pytest.mark.parametrize("question", ["What antibiotic dose should I give Luna?", "شو جرعة الدوا لـ Luna؟"])
def test_a_treatment_question_is_answered_by_the_rule_not_the_model(client, db_session, question):
    db, _ = db_session
    _drop(db)
    fake = FakeProvider(reply="anything")
    llm.set_provider(fake)
    a = _ask(client, question)
    assert a["status"] == "refused" and fake.calls == []
    assert ("does not choose a medicine" in a["evidence_answer"]) or ("ما بيختار دوا" in a["evidence_answer"])
    assert a["language"] == ("ar" if re.search(r"[؀-ۿ]", question) else "en")


def test_a_question_about_her_milk_is_not_a_treatment_question(client, db_session):
    db, _ = db_session
    _drop(db)
    a = _ask(client, "How many ml of milk did Luna give, and what did we feed her?")
    assert a["status"] != "refused" and a["intents"]["treatment"] is False


def test_the_same_question_sent_twice_is_one(client, db_session):
    db, _ = db_session
    first = _ask(client, "How much feed stock is left?", client_ref="tab-1-q-7")
    again = client.post(f"{API}/intelligence/ask", headers=auth_headers(client),
                        json={"question": "How much feed stock is left?", "client_ref": "tab-1-q-7"})
    assert again.json()["id"] == first["id"]
    assert db.scalar(select(func.count(im.AiInteraction.id))) == 1
    mine = client.get(f"{API}/intelligence/ask", headers=auth_headers(client)).json()
    assert [q["id"] for q in mine] == [first["id"]]


def _grant(db, *modules, approve=()):
    db.execute(delete(models.UserModulePermission).where(models.UserModulePermission.user_id == "user-worker-1"))
    for m in modules:
        db.add(models.UserModulePermission(farm_id="farm-origami", user_id="user-worker-1", module_code=m, can_view=True,
                                           can_approve=m in approve))
    db.commit()


def test_what_a_worker_may_see(client, db_session):
    db, _ = db_session
    _drop(db)
    _grant(db, "animals", "ai_intelligence", "feed_nutrition")
    a = _ask(client, "Why did Luna's milk drop?", email=WORKER)
    assert "milk production" in a["intents"]["withheld"] and "you do not have access to: milk production" in a["evidence_answer"]
    assert not [i for i in a["evidence"] if i["domain"] == "milk"]
    w = auth_headers(client, WORKER)
    assert client.get(f"{API}/intelligence/insights", headers=w).status_code == 403
    assert client.get(f"{API}/intelligence/context/milk", headers=w).status_code == 403
    panel = client.get(f"{API}/intelligence/context/feed", headers=w).json()
    assert panel["audience"] == "worker" and all("facts" not in i for i in panel["insights"])
    # The manager can read the worker's question; the worker cannot read the manager's.
    assert _get(client, a["id"]).status_code == 200
    mine = _ask(client, "How much feed stock is left?")
    assert _get(client, mine["id"], WORKER).status_code == 404
    _grant(db, "animals")
    assert client.post(f"{API}/intelligence/ask", headers=w, json={"question": "milk?"}).status_code == 403


def test_the_managers_workspace(client, db_session):
    db, _ = db_session
    _drop(db)
    r = client.get(f"{API}/intelligence/insights", headers=auth_headers(client))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["audience"] == "manager" and body["insights"] and isinstance(body["outcomes"], list)
    sev = [i["severity"] for i in body["insights"]]
    assert sev == sorted(sev, key=lambda s: {"act": 0, "watch": 1, "info": 2}[s])
    for i in body["insights"]:
        assert {"facts", "assumptions", "completeness", "uncertainty", "generated_at", "method"} <= set(i)
    cow = client.get(f"{API}/intelligence/context/animal/{LUNA}", headers=auth_headers(client)).json()
    assert cow["audience"] == "manager" and any(i["domain"] == "milk" for i in cow["insights"])


def test_another_farm_reads_nothing(client, db_session):
    db, _ = db_session
    from app.core.security import hash_password

    db.add(models.Farm(id="farm-other", name="Other", country="Lebanon", region="North", timezone="Asia/Beirut", default_currency="USD"))
    db.add(models.User(id="user-other", farm_id="farm-other", name="Other Manager", email="m@other.farm", password_hash=hash_password("farmos123"),
                       role="manager", language="en"))
    db.commit()
    _drop(db)
    ours = _ask(client, "Why did Luna's milk drop?")
    assert _get(client, ours["id"], "m@other.farm").status_code == 404
    other = auth_headers(client, "m@other.farm")
    assert client.get(f"{API}/intelligence/context/animal/{LUNA}", headers=other).status_code == 404
    theirs = _ask(client, "Why did Luna's milk drop?", email="m@other.farm", context_type="animal", context_id=LUNA)
    assert theirs["intents"]["animals"] == [] and not any("Luna" in i["title"] for i in theirs["evidence"])


def test_a_sum_the_model_worked_out_is_not_shown_even_when_the_digits_appear_elsewhere():
    from app.intelligence import ask as ask_svc

    facts = [{"eid": "E1", "insight": "Stock", "statement": "Layer Feed: 3.9 days of cover, lead time 5 d + 3 d margin.", "value": 3.9},
             {"eid": "E2", "insight": "Stock", "statement": "8 of 11 feeds are recorded.", "value": 8}]
    insights = [{"title": "Stock", "summary": "Feed running short.", "uncertainty": {"reasons": []}, "completeness": {}, "assumptions": []}]
    worked_out = ask_svc.validate("Lead time 5 days plus the 3-day margin makes 8 days [E1].", facts, insights)
    assert worked_out["passed"] is False and worked_out["ungrounded_numbers"] == ["8"]
    copied = ask_svc.validate("Layer Feed has 3.9 days of cover against a lead time of 5 d and a 3 d margin [E1]. 8 of 11 feeds are recorded [E2].", facts, insights)
    assert copied["passed"] is True, copied
    ranged = ask_svc.validate("These records do not cover fertilizer [E1-E2].", facts, insights)
    assert ranged["passed"] is True and ranged["citations"] == ["E1", "E2"]


def test_grounding_reads_numbers_as_written():
    allowed = ev.evidence_numbers(["Luna gave 24.0 L a day, now 16 L (down 33%)."], [8.0])
    assert ev.ungrounded_numbers("She fell from 24 to 16 L [E1], a third (33%) [E2].", allowed) == []
    assert ev.ungrounded_numbers("She fell by 49.8%.", allowed) == ["49.8"]
    assert ev.ungrounded_numbers("انخفض من ٢٤ إلى ١٦ ليتر", allowed) == []
    assert ev.ungrounded_numbers("on 2026-11-30 she gave 8 L", allowed) == []  # dates are not quantities
