"""The language model behind an interface: Ollama (local, free) or none.

Configured by environment, so a farm can change the model without a code
change:

    FARMOS_LLM_PROVIDER   "ollama" or "none" (default "none")
    FARMOS_LLM_URL        default http://127.0.0.1:11434
    FARMOS_LLM_MODEL      default qwen3.5:4b (qwen3.5:9b and others work)
    FARMOS_LLM_TIMEOUT_S  default 240 — a 4B model on a farm CPU is slow
    FARMOS_LLM_NUM_CTX    default 8192
    FARMOS_LLM_KEEP_ALIVE default 15m — the model is unloaded after this long unused, which also empties
                          the model server's prompt cache (v0.8.32)
    FARMOS_LLM_MIN_FREE_MB  default 1500 — below this much free memory on the server no narrative is asked
                          for: the evidence answer stands, and PostgreSQL keeps its memory
    FARMOS_LLM_MAX_MODEL_MB default 0 (off) — when the model server on this machine holds more than this,
                          the model is unloaded after the answer, so its cache cannot keep growing

No paid API, no network beyond the farm's own server. A provider that is
down, slow or wrong only costs the narrative: the evidence answer stands.
"""
from __future__ import annotations

import json
import os
import time
import urllib.parse
import urllib.error
import urllib.request
from dataclasses import dataclass, field


# The model server is on the farm network: never through an HTTP(S) proxy set for the internet.
_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def meminfo() -> dict[str, int]:
    """MemTotal and MemAvailable in MB from /proc/meminfo; empty where there is none (not Linux)."""
    out: dict[str, int] = {}
    try:
        with open("/proc/meminfo", encoding="ascii") as fh:
            for line in fh:
                name, _, rest = line.partition(":")
                if name in ("MemTotal", "MemAvailable"):
                    out[name] = int(rest.split()[0]) // 1024
    except (OSError, ValueError, IndexError):
        return {}
    return out


def model_server_rss_mb() -> int | None:
    """Resident memory of the Ollama processes on this machine (server and runners), in MB; None if none is seen."""
    total, seen = 0, False
    try:
        pids = [p for p in os.listdir("/proc") if p.isdigit()]
    except OSError:
        return None
    for pid in pids:
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as fh:
                cmd = fh.read().replace(b"\0", b" ").decode(errors="replace")
            if "ollama" not in cmd and "llama-server" not in cmd:
                continue
            with open(f"/proc/{pid}/status", encoding="ascii", errors="replace") as fh:
                for line in fh:
                    if line.startswith("VmRSS:"):
                        total += int(line.split()[1]) // 1024
                        seen = True
                        break
        except (OSError, ValueError, IndexError):
            continue
    return total if seen else None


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

    def __init__(self, url: str, model: str, *, timeout_s: float = 240.0, num_ctx: int = 8192, keep_alive: str = "15m",
                 min_free_mb: int = 1500, max_model_mb: int = 0):
        self.url = url.rstrip("/")
        self.model = model
        self.timeout_s = timeout_s
        self.num_ctx = num_ctx
        self.keep_alive = keep_alive
        self.min_free_mb = min_free_mb
        self.max_model_mb = max_model_mb
        self._status: tuple[float, dict] | None = None
        # Read the machine's memory only when the model server runs on it.
        self.local = (urllib.parse.urlparse(self.url).hostname or "") in ("127.0.0.1", "localhost", "::1")
        self.memory_reader = meminfo
        self.rss_reader = model_server_rss_mb

    def memory(self) -> dict:
        """What the model holds and what is left: for /intelligence/status and the operator."""
        out: dict = {"min_free_mb": self.min_free_mb, "max_model_mb": self.max_model_mb or None, "keep_alive": self.keep_alive,
                     "measured_here": self.local}
        if self.local:
            m = self.memory_reader()
            out.update(total_mb=m.get("MemTotal"), available_mb=m.get("MemAvailable"), model_server_mb=self.rss_reader())
        try:
            ps = self._call("/api/ps", None, 3)
            out["loaded"] = [{"model": x.get("name"), "size_mb": int((x.get("size") or 0) / 1_048_576), "unloads_at": x.get("expires_at")}
                             for x in ps.get("models", [])]
        except LLMError:
            out["loaded"] = None
        warnings = []
        if out.get("available_mb") is not None and out["available_mb"] < self.min_free_mb:
            warnings.append(f"Only {out['available_mb']} MB free on the server, below {self.min_free_mb} MB: answers come from the records alone.")
        if self.max_model_mb and (out.get("model_server_mb") or 0) > self.max_model_mb:
            warnings.append(f"The model server holds {out['model_server_mb']} MB, above {self.max_model_mb} MB: it is unloaded after the next answer.")
        out["warnings"] = warnings
        return out

    def _unload(self) -> None:
        """Ask Ollama to unload the model now: its memory, prompt cache included, is released."""
        try:
            self._call("/api/generate", {"model": self.model, "keep_alive": 0}, 30)
        except LLMError:
            pass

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
        if self.local and self.min_free_mb:
            free = self.memory_reader().get("MemAvailable")
            if free is not None and free < self.min_free_mb:
                raise LLMError(f"Not enough free memory on the server for the model ({free} MB, below {self.min_free_mb} MB).")
        body = {"model": self.model, "stream": False, "think": False, "keep_alive": self.keep_alive,
                "options": {"temperature": temperature, "num_ctx": self.num_ctx, "num_predict": max_tokens},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        started = time.monotonic()
        d = self._call("/api/chat", body, self.timeout_s)
        text = ((d.get("message") or {}).get("content") or "").strip()
        if not text:
            raise LLMError("The model returned an empty answer.")
        ns = 1_000_000
        unloaded = False
        if self.local and self.max_model_mb:
            held = self.rss_reader()
            if held is not None and held > self.max_model_mb:
                self._unload()
                unloaded = True
        return LLMResult(text=text, model=d.get("model") or self.model, prompt_tokens=d.get("prompt_eval_count"),
                         completion_tokens=d.get("eval_count"),
                         duration_ms=int(d["total_duration"] / ns) if d.get("total_duration") else int((time.monotonic() - started) * 1000),
                         load_ms=int(d["load_duration"] / ns) if d.get("load_duration") else None,
                         raw={**{k: d.get(k) for k in ("prompt_eval_duration", "eval_duration", "done_reason")},
                              "unloaded_for_memory": unloaded})


_provider: Provider | None = None


def configured() -> Provider:
    kind = os.environ.get("FARMOS_LLM_PROVIDER", "none").strip().lower()
    if kind == "ollama":
        return OllamaProvider(os.environ.get("FARMOS_LLM_URL", "http://127.0.0.1:11434"), os.environ.get("FARMOS_LLM_MODEL", "qwen3.5:4b"),
                              timeout_s=float(os.environ.get("FARMOS_LLM_TIMEOUT_S", "240")),
                              num_ctx=int(os.environ.get("FARMOS_LLM_NUM_CTX", "8192")),
                              keep_alive=os.environ.get("FARMOS_LLM_KEEP_ALIVE", "15m"),
                              min_free_mb=int(os.environ.get("FARMOS_LLM_MIN_FREE_MB", "1500")),
                              max_model_mb=int(os.environ.get("FARMOS_LLM_MAX_MODEL_MB", "0")))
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
