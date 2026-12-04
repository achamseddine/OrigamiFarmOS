"""The language model behind an interface: Ollama (local, free) or none.

Configured by environment, so a farm can change the model without a code
change:

    FARMOS_LLM_PROVIDER   "ollama" or "none" (default "none")
    FARMOS_LLM_URL        default http://127.0.0.1:11434
    FARMOS_LLM_MODEL      default qwen3.5:4b (qwen3.5:9b and others work)
    FARMOS_LLM_TIMEOUT_S  default 240 — a 4B model on a farm CPU is slow
    FARMOS_LLM_NUM_CTX    default 8192

No paid API, no network beyond the farm's own server. A provider that is
down, slow or wrong only costs the narrative: the evidence answer stands.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field


# The model server is on the farm network: never through an HTTP(S) proxy set for the internet.
_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class LLMError(Exception):
    """The model could not answer (down, timed out, malformed reply)."""


@dataclass
class LLMResult:
    text: str
    model: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    duration_ms: int | None = None
    load_ms: int | None = None
    raw: dict = field(default_factory=dict)


class Provider:
    name = "none"
    model: str | None = None

    def status(self) -> dict:
        return {"provider": self.name, "model": self.model, "available": False, "reason": "No language model is configured."}

    def generate(self, system: str, user: str, *, max_tokens: int = 400, temperature: float = 0.1) -> LLMResult:
        raise LLMError("No language model is configured.")


class DisabledProvider(Provider):
    pass


class OllamaProvider(Provider):
    name = "ollama"

    def __init__(self, url: str, model: str, *, timeout_s: float = 240.0, num_ctx: int = 8192):
        self.url = url.rstrip("/")
        self.model = model
        self.timeout_s = timeout_s
        self.num_ctx = num_ctx
        self._status: tuple[float, dict] | None = None

    def _call(self, path: str, body: dict | None, timeout: float) -> dict:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(f"{self.url}{path}", data=data, method="POST" if body is not None else "GET",
                                     headers={"Content-Type": "application/json"})
        try:
            with _DIRECT.open(req, timeout=timeout) as resp:  # noqa: S310 - a configured local URL
                return json.loads(resp.read().decode())
        except urllib.error.HTTPError as exc:
            raise LLMError(f"The model server refused the request ({exc.code}).") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise LLMError(f"The model server did not answer: {getattr(exc, 'reason', exc)}.") from exc
        except json.JSONDecodeError as exc:
            raise LLMError("The model server sent an unreadable reply.") from exc

    def status(self) -> dict:
        """Reachable and the model pulled — cached 30 s so a page never waits on it."""
        if self._status and time.monotonic() - self._status[0] < 30:
            return self._status[1]
        try:
            tags = self._call("/api/tags", None, 3)
            names = {m.get("name") for m in tags.get("models", [])}
            ok = self.model in names or f"{self.model}:latest" in names
            out = {"provider": self.name, "model": self.model, "available": ok,
                   "reason": None if ok else f"The model {self.model} is not pulled on the model server."}
        except LLMError as exc:
            out = {"provider": self.name, "model": self.model, "available": False, "reason": str(exc)}
        self._status = (time.monotonic(), out)
        return out

    def generate(self, system: str, user: str, *, max_tokens: int = 400, temperature: float = 0.1) -> LLMResult:
        body = {"model": self.model, "stream": False, "think": False,
                "options": {"temperature": temperature, "num_ctx": self.num_ctx, "num_predict": max_tokens},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        started = time.monotonic()
        d = self._call("/api/chat", body, self.timeout_s)
        text = ((d.get("message") or {}).get("content") or "").strip()
        if not text:
            raise LLMError("The model returned an empty answer.")
        ns = 1_000_000
        return LLMResult(text=text, model=d.get("model") or self.model, prompt_tokens=d.get("prompt_eval_count"),
                         completion_tokens=d.get("eval_count"),
                         duration_ms=int(d["total_duration"] / ns) if d.get("total_duration") else int((time.monotonic() - started) * 1000),
                         load_ms=int(d["load_duration"] / ns) if d.get("load_duration") else None,
                         raw={k: d.get(k) for k in ("prompt_eval_duration", "eval_duration", "done_reason")})


_provider: Provider | None = None


def configured() -> Provider:
    kind = os.environ.get("FARMOS_LLM_PROVIDER", "none").strip().lower()
    if kind == "ollama":
        return OllamaProvider(os.environ.get("FARMOS_LLM_URL", "http://127.0.0.1:11434"), os.environ.get("FARMOS_LLM_MODEL", "qwen3.5:4b"),
                              timeout_s=float(os.environ.get("FARMOS_LLM_TIMEOUT_S", "240")),
                              num_ctx=int(os.environ.get("FARMOS_LLM_NUM_CTX", "8192")))
    return DisabledProvider()


def provider() -> Provider:
    global _provider
    if _provider is None:
        _provider = configured()
    return _provider


def set_provider(p: Provider | None) -> None:
    """Tests (and a settings change) swap the model; None re-reads the environment."""
    global _provider
    _provider = p
