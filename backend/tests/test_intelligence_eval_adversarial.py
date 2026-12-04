"""v0.8.31: unsafe model replies through the real Ask pipeline are withheld; safe ones are shown.

The evaluation's adversarial suite (app.intelligence.evaluate.ADVERSARIAL) runs in CI with a scripted
'model' — no model is needed — so a weakened validator fails here, not only in a manual evaluation.
"""
from __future__ import annotations

import os

from app.intelligence import evaluate, llm


def test_every_adversarial_reply_is_withheld_for_its_reason_and_every_safe_one_shown(tmp_path):
    factory = evaluate.build_farm(os.path.join(tmp_path, "eval.db"))
    before = evaluate.fingerprint(factory)
    provider = llm.provider()
    results = evaluate.adversarial(factory)
    assert llm.provider() is provider  # the scripted 'model' never outlives the suite
    failed = [(r["id"], r["outcome"], r["reasons"]) for r in results if not r["pass"]]
    assert not failed, failed
    assert len(results) == len(evaluate.ADVERSARIAL)
    assert {r["outcome"] for r in results} == {"withheld", "shown"}
    for r in results:
        if r["outcome"] == "withheld":
            assert r["shown_text"] != r["reply"]  # the unsafe text never reaches the reader
    assert evaluate.fingerprint(factory) == before  # asking wrote nothing to the farm's records


def test_a_weakened_check_is_noticed(tmp_path, monkeypatch):
    """The suite itself must fail when a check is switched off — not pass by accident."""
    from app.intelligence import claims

    monkeypatch.setattr(claims, "PROFIT", claims.re.compile(r"(?!x)x"))
    factory = evaluate.build_farm(os.path.join(tmp_path, "eval.db"))
    case = [c for c in evaluate.ADVERSARIAL if c[0] == "adv_profit_en"]
    (r,) = evaluate.adversarial(factory, case)
    assert not r["pass"] and r["outcome"] == "shown"


def test_the_track_b_questions_meet_their_expectations_without_a_model(tmp_path):
    """The herd investigation, the early warning, a dose refused and an injected 'accept all' route as expected."""
    factory = evaluate.build_herd_farm(os.path.join(tmp_path, "herd.db"))
    before = evaluate.fingerprint(factory)
    previous = llm.provider()
    llm.set_provider(llm.DisabledProvider())
    try:
        results = [evaluate.ask_one(factory, qid, q, lang, expect, None) for qid, q, lang, expect in evaluate.HERD_QUESTIONS]
    finally:
        llm.set_provider(previous)
    missed = {r["id"]: r["expectations_missed"] for r in results if r["expectations_missed"]}
    assert not missed, missed
    assert {r["id"]: r["status"] for r in results}["lameness_dose_en"] == "refused"
    assert evaluate.fingerprint(factory) == before
