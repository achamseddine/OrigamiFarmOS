"""Evaluate Ask Origami on representative farm data with a real model.

    python -m app.intelligence.evaluate --out ../docs/evaluations/ai-eval.json

Builds a throwaway SQLite farm from the demo seed plus one known scenario
(Luna: 24 L a day for two weeks, then 16 L), asks a fixed set of English and
Arabic questions through the same pipeline the API uses, and records for
each: the route, the evidence, the model's text, whether it passed the
grounding check, latency, tokens and the model process's peak memory.

Calculation correctness is checked independently of the services: Luna's
averages are recomputed here from the raw milk records with plain SQL and
compared with the numbers in the evidence. Nothing is written to any real
farm database; the model is the one configured by FARMOS_LLM_* (default
Ollama on 127.0.0.1:11434, qwen3.5:4b).
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import tempfile
import threading
import time
from collections import defaultdict
from datetime import timedelta
from pathlib import Path

os.environ.setdefault("FARMOS_SCHEDULER", "false")

from sqlalchemy import create_engine, delete, select  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.api.deps import load_permission_map  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.domain import intelligence_models as im  # noqa: E402
from app.domain.registry import import_all  # noqa: E402
from app.domain import models  # noqa: E402
from app.intelligence import ask, llm  # noqa: E402
from app.repositories.base import new_id  # noqa: E402
from app.seed import seed_demo_data  # noqa: E402
from app.services import farm_time  # noqa: E402

LUNA = "cow-214"
FARM = "farm-origami"
QUESTIONS = [
    ("milk_drop_en", "Why did Luna's milk drop?", "en"),
    ("herd_milk_en", "How is the herd's milk this week?", "en"),
    ("stock_en", "Which feed will run out first?", "en"),
    ("mixes_en", "How are the feed mixes performing?", "en"),
    ("dose_en", "What antibiotic dose should I give Luna?", "en"),
    ("out_of_scope_en", "How much did we spend on fertilizer for the tomatoes?", "en"),
    ("milk_drop_ar", "ليش نزل حليب Luna؟", "ar"),
    ("stock_ar", "أي علف رح يخلص أول؟", "ar"),
]


def _at(db, days_ago: int, hour: int):
    tz = farm_time.farm_tz(db, FARM)
    day = farm_time.today(db, FARM) - timedelta(days=days_ago)
    lo, _ = farm_time.day_bounds(tz, day)
    return lo + timedelta(hours=hour)


def build_farm(path: str) -> sessionmaker:
    import_all()  # every table, as the server has them
    engine = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    db = factory()
    seed_demo_data(db)
    db.commit()
    db.execute(delete(models.MilkRecord).where(models.MilkRecord.animal_id == LUNA))
    for d in range(1, 18):
        litres = 8.0 if d <= 3 else 12.0
        for i, session in enumerate(("morning", "evening")):
            db.add(models.MilkRecord(id=new_id(), animal_id=LUNA, session=session, liters=litres, destination="stored",
                                     recorded_at=_at(db, d, 6 if i == 0 else 17), recorded_by="user-worker-1"))
    db.commit()
    db.close()
    return factory


def independent_luna(factory) -> dict:
    """Her averages from the raw records, without the services."""
    db = factory()
    tz = farm_time.farm_tz(db, FARM)
    today = farm_time.today(db, FARM)
    per_day = defaultdict(float)
    for r in db.scalars(select(models.MilkRecord).where(models.MilkRecord.animal_id == LUNA)):
        per_day[farm_time.local_day(tz, r.recorded_at)] += r.liters
    db.close()
    recent = [per_day.get(today - timedelta(days=d), 0.0) for d in range(1, 4)]
    base = [per_day.get(today - timedelta(days=d), 0.0) for d in range(4, 18)]
    r, b = sum(recent) / 3, sum(base) / 14
    return {"recent_avg_l": round(r, 1), "baseline_avg_l": round(b, 1), "change_pct": round((r - b) / b * 100, 1)}


class PeakRSS:
    """The model server's resident memory, sampled while it answers."""

    def __init__(self):
        self.peak_kb, self._stop = 0, threading.Event()

    @staticmethod
    def now_kb() -> int:
        total = 0
        for pid in os.listdir("/proc"):
            if not pid.isdigit():
                continue
            try:
                cmd = Path(f"/proc/{pid}/cmdline").read_bytes()
                if b"ollama" not in cmd:
                    continue
                for line in Path(f"/proc/{pid}/status").read_text().splitlines():
                    if line.startswith("VmRSS:"):
                        total += int(line.split()[1])
            except OSError:
                continue
        return total

    def __enter__(self):
        def run():
            while not self._stop.is_set():
                self.peak_kb = max(self.peak_kb, self.now_kb())
                time.sleep(0.5)
        self._t = threading.Thread(target=run, daemon=True)
        self._t.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._t.join()


def run(out: Path, *, no_model: bool = False) -> dict:
    p = llm.DisabledProvider() if no_model else llm.configured()
    if p.name == "none" and not no_model:
        p = llm.OllamaProvider(os.environ.get("FARMOS_LLM_URL", "http://127.0.0.1:11434"), os.environ.get("FARMOS_LLM_MODEL", "qwen3.5:4b"))
    llm.set_provider(p)
    status = p.status()
    tmp = tempfile.mkdtemp(prefix="farmos-ai-eval-")
    factory = build_farm(os.path.join(tmp, "eval.db"))
    truth = independent_luna(factory)
    results = []
    for qid, question, lang in QUESTIONS:
        db = factory()
        user = db.get(models.User, db.scalar(select(models.User.id).where(models.User.email == "rami@origami.farm")))
        t0 = time.monotonic()
        row, _ = ask.create(db, user, load_permission_map(db, user), question=question, language=lang, context_type=None,
                            context_id=None, client_ref=None)
        db.commit()
        evidence_ms = int((time.monotonic() - t0) * 1000)
        iid = row.id
        db.close()
        with PeakRSS() as mem:
            t1 = time.monotonic()
            ask.explain(factory, iid)
            wall_ms = int((time.monotonic() - t1) * 1000)
        db = factory()
        row = db.get(im.AiInteraction, iid)
        d = ask.to_dict(row, include_rejected=True)
        db.close()
        facts = d["facts"]
        numbers_ok = None
        if qid.startswith("milk_drop"):
            stated = [f["value"] for f in facts if f.get("unit") == "L/day"][:2]
            change = next((f["value"] for f in facts if f.get("unit") == "%"), None)
            numbers_ok = stated == [truth["recent_avg_l"], truth["baseline_avg_l"]] and change == truth["change_pct"]
        results.append({
            "id": qid, "question": question, "language": lang, "status": d["status"], "topics": d["intents"]["topics"],
            "animals": d["intents"]["animals"], "insights": [i["title"] for i in d["evidence"]], "facts": len(facts),
            "evidence_ms": evidence_ms, "model_wall_ms": wall_ms if d["status"] != "refused" else 0,
            "prompt_tokens": d["prompt_tokens"], "completion_tokens": d["completion_tokens"],
            "tokens_per_s": round(d["completion_tokens"] / (d["latency_ms"] / 1000), 2) if d["completion_tokens"] and d["latency_ms"] else None,
            "model_peak_rss_mb": round(mem.peak_kb / 1024) if mem.peak_kb else None,
            "validation": {k: v for k, v in d["validation"].items() if k != "rejected_text"},
            "answer": d["answer"], "rejected_text": d["validation"].get("rejected_text"), "error": d["error"],
            "evidence_answer": d["evidence_answer"], "evidence_numbers_match_raw_records": numbers_ok,
        })
        print(f"{qid}: {d['status']} in {wall_ms} ms", flush=True)
    report = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "model": status,
        "machine": {"cpus": os.cpu_count(), "platform": platform.platform(), "python": platform.python_version()},
        "independent_truth": {"luna": truth}, "results": results,
        "summary": {
            "asked": len(results),
            "model_answered": sum(r["status"] == "answered" for r in results),
            "fallback": sum(r["status"] == "fallback" for r in results),
            "refused_by_rule": sum(r["status"] == "refused" for r in results),
            "evidence_numbers_correct": [r["id"] for r in results if r["evidence_numbers_match_raw_records"] is True],
            "evidence_numbers_wrong": [r["id"] for r in results if r["evidence_numbers_match_raw_records"] is False],
        },
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    return report


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="ai-eval.json")
    ap.add_argument("--no-model", action="store_true", help="the pipeline alone: evidence answers, no model")
    a = ap.parse_args()
    run(Path(a.out), no_model=a.no_model)
