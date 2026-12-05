"""v0.8.32: the local model's memory is bounded and visible.

The v0.8.31 evaluation saw the model server grow from 4.4 to 9.5 GB over 50 answers. These tests pin the
safeguards that do not depend on the model: no narrative is asked for when the server is short of memory
(the evidence answer stands), the model is unloaded when it holds more than the limit set, it is asked to
unload itself after an idle period, and /intelligence/status reports what it holds.
"""
from __future__ import annotations

import pytest

from app.intelligence import llm
from tests.conftest import auth_headers


class Recorder(llm.OllamaProvider):
    def __init__(self, **kw):
        super().__init__("http://127.0.0.1:11434", "qwen3.5:4b", **kw)
        self.calls: list[tuple[str, dict | None]] = []

    def _call(self, path, body, timeout):
        self.calls.append((path, body))
        if path == "/api/chat":
            return {"message": {"content": "From the records [F1]."}, "model": self.model, "total_duration": 2_000_000}
        if path == "/api/ps":
            return {"models": [{"name": "qwen3.5:4b", "size": 3_500 * 1_048_576, "expires_at": "2026-12-05T10:15:00Z"}]}
        if path == "/api/tags":
            return {"models": [{"name": "qwen3.5:4b"}]}
        return {}


def test_no_narrative_when_the_server_is_short_of_memory():
    p = Recorder(min_free_mb=1500)
    p.memory_reader = lambda: {"MemTotal": 16000, "MemAvailable": 900}
    with pytest.raises(llm.LLMError, match="Not enough free memory"):
        p.generate("system", "question")
    assert not any(path == "/api/chat" for path, _ in p.calls)  # the model was never asked


def test_keep_alive_is_sent_so_an_idle_model_is_unloaded():
    p = Recorder(keep_alive="10m")
    p.memory_reader = lambda: {"MemTotal": 16000, "MemAvailable": 9000}
    p.rss_reader = lambda: 4400
    r = p.generate("system", "question")
    body = next(b for path, b in p.calls if path == "/api/chat")
    assert body["keep_alive"] == "10m"
    assert r.raw["unloaded_for_memory"] is False


def test_unloaded_after_the_answer_when_it_holds_more_than_the_limit():
    p = Recorder(max_model_mb=7000)
    p.memory_reader = lambda: {"MemTotal": 16000, "MemAvailable": 5000}
    p.rss_reader = lambda: 9500
    r = p.generate("system", "question")
    assert r.text == "From the records [F1]."  # the answer is kept
    assert r.raw["unloaded_for_memory"] is True
    assert ("/api/generate", {"model": "qwen3.5:4b", "keep_alive": 0}) in p.calls


def test_no_limit_by_default_and_no_reading_of_a_remote_machine():
    remote = llm.OllamaProvider("http://10.0.0.5:11434", "qwen3.5:4b")
    remote.memory_reader = lambda: pytest.fail("a remote model server's memory is not this machine's")
    remote.rss_reader = lambda: pytest.fail("a remote model server's memory is not this machine's")
    remote._call = lambda path, body, timeout: {"message": {"content": "ok"}} if path == "/api/chat" else {"models": []}
    assert remote.generate("s", "u").text == "ok"
    assert remote.memory()["measured_here"] is False


def test_memory_report_with_warnings():
    p = Recorder(min_free_mb=1500, max_model_mb=7000)
    p.memory_reader = lambda: {"MemTotal": 16000, "MemAvailable": 1200}
    p.rss_reader = lambda: 9400
    m = p.memory()
    assert m["available_mb"] == 1200 and m["model_server_mb"] == 9400 and m["total_mb"] == 16000
    assert m["loaded"] == [{"model": "qwen3.5:4b", "size_mb": 3500, "unloads_at": "2026-12-05T10:15:00Z"}]
    assert len(m["warnings"]) == 2


def test_configured_from_the_environment(monkeypatch):
    monkeypatch.setenv("FARMOS_LLM_PROVIDER", "ollama")
    monkeypatch.setenv("FARMOS_LLM_KEEP_ALIVE", "5m")
    monkeypatch.setenv("FARMOS_LLM_MIN_FREE_MB", "2048")
    monkeypatch.setenv("FARMOS_LLM_MAX_MODEL_MB", "7168")
    p = llm.configured()
    assert (p.keep_alive, p.min_free_mb, p.max_model_mb) == ("5m", 2048, 7168)


def test_readers_work_on_this_machine():
    m = llm.meminfo()
    if m:  # Linux
        assert m["MemTotal"] > 0 and 0 <= m["MemAvailable"] <= m["MemTotal"]
    rss = llm.model_server_rss_mb()
    assert rss is None or rss >= 0


def test_status_endpoint_reports_memory(client):
    previous = llm.provider()
    p = Recorder()
    p.memory_reader = lambda: {"MemTotal": 16000, "MemAvailable": 9000}
    p.rss_reader = lambda: 4400
    llm.set_provider(p)
    try:
        r = client.get("/api/v1/intelligence/status", headers=auth_headers(client))
    finally:
        llm.set_provider(previous)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["available"] is True
    assert body["memory"]["model_server_mb"] == 4400
    assert body["memory"]["warnings"] == []
