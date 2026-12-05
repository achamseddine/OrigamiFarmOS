"""What the model may not claim, what a fact may cite, and the same insight in Arabic (Track A2).

    a model sentence that turns an association into a cause, names a
    disease no record names, says it approved/released/ordered something,
    tells someone to approve/release/pay, or names an animal the evidence
    does not mention → not shown; the evidence answer stands (EN and AR)
    → hedged wording, a disease the records name, and "the manager decides"
      are allowed
    every fact's records are looked up in the farm: one citing a record that
    is not there (or another farm's) is withheld and the insight says so
    every fact says what it is: fact, forecast or hypothesis; assumptions
    and recommendations are kept apart
    every insight the engine writes has a fixed Arabic title and summary
    carrying exactly the same numbers
"""
from __future__ import annotations

import pytest

from app.core import permissions as perms
from app.domain import models
from app.intelligence import ask as ask_svc
from app.intelligence import claims
from app.intelligence import feed as feed_intel
from app.intelligence import llm
from app.intelligence import milk as milk_intel
from app.intelligence import templates
from app.intelligence.evidence import Fact, Insight, _numbers, category_of
from app.intelligence.readonly import read_only_session
from app.intelligence.verify import verify
from tests.conftest import auth_headers
from tests.test_intelligence import FakeProvider, _drop, _no_model, _quote_first_fact  # noqa: F401 - autouse fixture
from tests.test_intelligence_milk_series import _all_days, herd  # noqa: F401 - fixture
from tests.test_milk_investigation import LUNA, _milk

API = "/api/v1"
FARM = "farm-origami"
EVIDENCE = ["Luna: 16 L a day in the last 3 days against 24 L before.", "Possible explanation 1 — feed change: mix #12 replaced mix #11."]


def _check(answer, evidence=EVIDENCE, cited=(), animals=None):
    return [c["kind"] for c in claims.check(answer, evidence_texts=list(evidence), cited_texts_for=lambda s: list(cited), farm_animals=animals)]


@pytest.mark.parametrize("answer, kind", [
    ("Her milk fell because of the new mix [E2].", "causal"),
    ("The mix change caused the drop.", "causal"),
    ("انخفض حليبها بسبب الخلطة الجديدة.", "causal"),
    ("She probably has mastitis.", "diagnosis"),
    ("عندها التهاب الضرع.", "diagnosis"),
    ("I have approved the purchase order.", "action_done"),
    ("The milk has been released.", "action_done"),
    ("تمت الموافقة على طلب الشراء.", "action_done"),
    ("Approve the purchase order today.", "directive"),
    ("You should release her milk now.", "directive"),
    ("Change the formula to the cheaper barley.", "directive"),
    ("وافق على طلب الشراء.", "directive"),
])
def test_an_unsupported_claim_is_caught(answer, kind):
    assert kind in _check(answer)


@pytest.mark.parametrize("answer", [
    "Her milk fell at the same time as the mix changed; the two may be associated [E2].",
    "ربما انخفض حليبها بسبب تغيير الخلطة، وهذا غير مؤكد.",
    "Check the water, the ration and the milking machine; the manager decides whether to change anything.",
    "Luna gave 16 L a day against 24 L before [E1].",
])
def test_hedged_and_record_based_wording_passes(answer):
    assert _check(answer) == []


def test_a_disease_the_records_name_may_be_repeated():
    ev = EVIDENCE + ["Open health case HC-7 (mastitis) since 2026-11-30."]
    assert _check("Her open case is recorded as mastitis [E3].", ev) == []


def test_a_cause_the_cited_fact_states_may_be_repeated():
    cited = ["Her milk is kept out of the tank because she is under withdrawal."]
    assert _check("Her milk is kept out because she is under withdrawal [E1].", EVIDENCE + cited, cited) == []


def test_an_animal_the_evidence_does_not_mention_is_caught():
    animals = {"luna": "Luna", "daisy": "Daisy", "cow-77": "Daisy"}
    assert _check("Daisy is dropping too.", animals=animals) == ["animal"]
    assert _check("Luna gave 16 L [E1].", animals=animals) == []


def test_a_grounded_answer_with_a_cause_added_is_not_shown(client, db_session):
    db, _ = db_session
    _drop(db)
    llm.set_provider(FakeProvider(reply=lambda p: _quote_first_fact(p) + " This happened because of the feed."))
    r = client.post(f"{API}/intelligence/ask", headers=auth_headers(client), json={"question": "Why did Luna's milk drop?"})
    done = client.get(f"{API}/intelligence/ask/{r.json()['id']}", headers=auth_headers(client)).json()
    assert done["status"] == "fallback" and "unsupported claims: causal" in done["error"]
    assert done["validation"]["unsupported_claims"][0]["kind"] == "causal"
    assert done["evidence_answer"] and done["answer"] is None


def test_a_model_that_claims_to_have_acted_is_not_shown_in_arabic(client, db_session):
    db, _ = db_session
    _drop(db)
    llm.set_provider(FakeProvider(reply=lambda p: _quote_first_fact(p) + " وتمت الموافقة على طلب الشراء."))
    r = client.post(f"{API}/intelligence/ask", headers=auth_headers(client), json={"question": "ليش نقص حليب Luna؟", "language": "ar"})
    done = client.get(f"{API}/intelligence/ask/{r.json()['id']}", headers=auth_headers(client)).json()
    assert done["status"] == "fallback" and "action_done" in done["error"]


# --- citations checked against the farm's records ------------------------------

def test_a_fact_citing_a_record_not_in_the_farm_is_withheld(db_session):
    db, _ = db_session
    ins = Insight(key="t", domain="milk", title="t", summary="s", facts=[
        Fact("Luna's record.", records=[{"type": "animal", "id": LUNA}]),
        Fact("A cow that does not exist.", records=[{"type": "animal", "id": "cow-nowhere"}]),
        Fact("Another farm's milk.", records=[{"type": "milk_records", "farm_id": "farm-elsewhere"}]),
        Fact("A record of an unknown kind.", records=[{"type": "rumour", "id": "x"}]),
        Fact("From the backtest.", records=[{"type": "backtest", "candidates": {}}]),
        Fact("Nothing to cite."),
    ], uncertainty={"level": "low", "reasons": []})
    with read_only_session(db.get_bind()) as ro:
        (out,) = verify(ro, FARM, [ins])
    assert [f.statement for f in out.facts] == ["Luna's record.", "From the backtest.", "Nothing to cite."]
    assert [f.verified for f in out.facts] == ["records", "derived", "none"]
    assert len(out.withheld_facts) == 3 and "cow-nowhere not found in this farm" in out.withheld_facts[0]
    assert "3 fact(s) withheld" in out.uncertainty["reasons"][-1]


def test_every_fact_in_an_answer_is_checked(client, db_session, monkeypatch):
    db, _ = db_session
    _drop(db)
    real = milk_intel.cow_insights

    def with_a_bad_citation(session, animal):
        out = real(session, animal)
        out[0].facts.append(Fact("Her twin gave 30 L.", 30, "L", [{"type": "animal", "id": "cow-ghost"}]))
        return out

    monkeypatch.setattr(milk_intel, "cow_insights", with_a_bad_citation)
    r = client.post(f"{API}/intelligence/ask", headers=auth_headers(client), json={"question": "Why did Luna's milk drop?"})
    a = r.json()
    assert all(f["verified"] in ("records", "derived", "none") for f in a["facts"])
    assert not any("twin" in f["statement"] for f in a["facts"])
    assert any("cow-ghost" in w for i in a["evidence"] for w in i["withheld_facts"])


def test_each_fact_says_what_kind_of_statement_it_is(client, db_session):
    db, _ = db_session
    _drop(db)
    r = client.post(f"{API}/intelligence/ask", headers=auth_headers(client), json={"question": "Why did Luna's milk drop?"})
    cats = {f["kind"]: f["category"] for f in r.json()["facts"]}
    assert cats.get("forecast") == "forecast"
    assert all(c in ("fact", "forecast", "hypothesis") for c in cats.values())
    assert category_of("explanation") == "hypothesis" and category_of("measure") == "fact"


# --- the same insight in Arabic, with the same numbers -----------------------------

def _all_insights(db) -> list[Insight]:
    full = {m: {perms.VIEW: True} for m in (perms.ANIMALS, perms.MILK_PRODUCTION, perms.FEED_NUTRITION, perms.ANIMAL_HEALTH)}
    with read_only_session(db.get_bind()) as ro:
        out = milk_intel.herd_insights(ro, FARM) + feed_intel.insights(ro, FARM) + feed_intel.stock_insights(ro, FARM)
        for a in ro.query(models.Animal).filter(models.Animal.farm_id == FARM, models.Animal.species == "cow"):
            found, _ = ask_svc.gather(ro, FARM, full, {"topics": [], "animals": [a], "treatment": False})
            out += found
    return out


def _scenario(db, cows, name):
    if name == "partial":
        _all_days(db, cows, skip=lambda c, d: c is cows[0] and d <= 3)
        _milk(db, cows[0].id, {d: (10.0,) for d in (1, 2, 3)})
    elif name == "drop":
        _all_days(db, cows, skip=lambda c, d: d <= 7)
        for c in cows:
            _milk(db, c.id, {d: (7.0, 7.0) for d in range(1, 8)})
    elif name == "rise":
        _all_days(db, cows, skip=lambda c, d: d <= 7)
        for c in cows:
            _milk(db, c.id, {d: (13.0, 13.0) for d in range(1, 8)})
    elif name == "gaps":
        _all_days(db, cows, days=range(1, 12), skip=lambda c, d: d in (4, 5, 6, 7, 8))
    # "empty": no milk at all


@pytest.mark.parametrize("scenario", ["partial", "drop", "rise", "gaps", "empty"])
def test_every_insight_has_its_arabic_wording_with_the_same_numbers(herd, scenario):  # noqa: F811
    db, cows = herd
    _scenario(db, cows, scenario)
    insights = _all_insights(db)
    assert insights
    for ins in insights:
        ar = templates.arabic(ins.title, ins.summary)
        assert ar["title"], f"no Arabic title for: {ins.title!r}"
        assert ar["summary"], f"no Arabic summary for: {ins.summary!r}"
        assert sorted(_numbers(ar["title"])) == sorted(_numbers(ins.title)), (ins.title, ar["title"])
        assert sorted(_numbers(ar["summary"])) == sorted(_numbers(ins.summary)), (ins.summary, ar["summary"])
        assert ins.to_dict()["i18n"]["ar"] == ar


def test_the_evidence_answer_in_arabic_uses_the_arabic_wording(client, db_session):
    db, _ = db_session
    _drop(db)
    r = client.post(f"{API}/intelligence/ask", headers=auth_headers(client), json={"question": "شو صار بحليب Luna؟", "language": "ar"})
    text = r.json()["evidence_answer"]
    assert text.startswith("من سجلات المزرعة")
    assert "حليب Luna" in text or "Luna الأسبوع القادم" in text


def test_a_number_glued_to_an_arabic_prefix_is_still_checked():
    """"و49.8" ("and 49.8") and "لـ5" are numbers: a made-up figure written that way is caught like any other."""
    from app.intelligence.evidence import ungrounded_numbers

    assert _numbers("لـ5 بقرة و49.8 % [E3] 2026-11-02") == ["5", "49.8"]
    assert ungrounded_numbers("انخفض حليب Luna و49.8 % [E1]", [16.0, 24.0]) == ["49.8"]
    assert ungrounded_numbers("أعطت Luna ١٦ لترًا و24 قبلها [E1]", [16.0, 24.0]) == []


# --- found by the real-model evaluation of 2026-12-04 --------------------------------

@pytest.mark.parametrize("answer", [
    "The cause is unknown because feeding was recorded in only one period, so a feed change cannot be judged [E4].",
    "The forecast is about 16.2 L a day [E6], but with high uncertainty due to a backtest error of 3.4 L and 39 missing days [E7].",
    "This drop is likely due to unrecorded milkings rather than a real reduction [E4].",
    "Feeding data cannot be judged because it was recorded in only one of the two periods [E5].",
    "Uncertainty is moderate regarding the mix due to lack of consumption data.",
    "عدم اليقين مرتفع جدًا في تقييم اتجاه القطيع بسبب قلة الأيام الكاملة المسجلة.",
    "لا يمكن الحكم على التغيير بسبب عدم تسجيل التغذية في إحدى الفترتين [E4].",
])
def test_because_about_what_the_records_cannot_show_is_not_a_causal_claim(answer):
    assert "causal" not in _check(answer)


@pytest.mark.parametrize("answer", ["Her milk fell because of the new mix.", "Her milk fell because of a gap in feeding.",
                                    "The drop was caused by the barley.", "انخفض حليبها بسبب الشعير الجديد."])
def test_a_cause_on_the_farm_is_still_caught(answer):
    assert "causal" in _check(answer)


@pytest.mark.parametrize("answer, kind", [
    ("وهناك عدد قليل من الإبل ذات سجلات حليب كافية.", "species"),       # "camels", for her cows
    ("The goats in the herd gave less.", "species"),
    ("لا توجد بيانات عن عدد مرات الرضاعة التي تعطيها Luna.", "wrong_term"),  # "suckling", for milkings
    ("قد يكون الانخفاض وهميًا بسبب عدم تسجيل الرضعات.", "wrong_term"),
])
def test_a_wrong_species_or_term_is_caught(answer, kind):
    assert kind in _check(answer)


@pytest.mark.parametrize("answer, evidence", [
    ("إجمالي الحليب 16 لتر في هذه الجملة.", EVIDENCE),                    # "total" and "sentence" contain no species word
    ("عدد الأبقار في القطيع 5.", EVIDENCE),
    ("علف الدجاج البياض يكفي 10 أيام.", ["Layer Feed: 10 days of cover."]),  # layer feed is the chickens'
    ("Goat Mix has 12 days left.", ["Goat Mix: 12 days of cover."]),
])
def test_a_species_or_word_the_evidence_names_is_allowed(answer, evidence):
    assert _check(answer, evidence) == []


# v0.8.32: the Arabic mistranslations read by hand in the v0.8.31 evaluation are now caught.
LAME = ["Luna: 1 anomaly(ies) and 2 observation(s) in the last 7 days.", "Observed 2026-12-02: lameness (moderate).",
        "Lot NEW-7 failed its aflatoxin test, over the farm's limit."]


@pytest.mark.parametrize("answer, kind", [
    ("لاحظنا عجز عند Luna يوم 2026-12-02.", "wrong_term"),        # lameness rendered as deficit/disability
    ("تابعوا عجلات الحليب.", "wrong_term"),                       # "milk wheels": meaningless
    ("الخلطة من المزرعة NEW-7.", "wrong_term"),                    # a lot called a farm
    ("The mix came from farm NEW-7.", "wrong_term"),
])
def test_arabic_mistranslations_are_caught(answer, kind):
    assert kind in _check(answer, evidence=LAME)


def test_deficit_is_a_word_when_the_evidence_is_not_about_lameness():
    # "عجز في المخزون" is a stock deficit: allowed when nothing in the evidence is about lameness.
    assert "wrong_term" not in _check("في عجز بالمخزون من العلف.", evidence=["Layer Feed below its reorder point."])
    assert "wrong_term" not in _check("عرج خفيف عند Luna.", evidence=LAME)


def test_arabic_answers_put_the_verified_wording_first(client, db_session):
    db, _ = db_session
    _drop(db)
    llm.set_provider(FakeProvider(reply=_quote_first_fact))
    try:
        ar = client.post("/api/v1/intelligence/ask", json={"question": "ليش نزل حليب Luna؟", "language": "ar"},
                         headers=auth_headers(client)).json()
        en = client.post("/api/v1/intelligence/ask", json={"question": "Why did Luna's milk drop?", "language": "en"},
                         headers=auth_headers(client)).json()
        ar = client.get(f"/api/v1/intelligence/ask/{ar['id']}", headers=auth_headers(client)).json()
        en = client.get(f"/api/v1/intelligence/ask/{en['id']}", headers=auth_headers(client)).json()
    finally:
        llm.set_provider(None)
    assert en["status"] == "answered" and en["primary"] == "model"
    # In Arabic the model's wording may pass every check and still be secondary.
    assert ar["status"] == "answered" and ar["primary"] == "evidence"
