# Origami Intelligence — running the local model (operator guide)

Origami Intelligence works **without any model**: the server answers from the records, using the same
evidence, permissions and audit. A local model only words those answers. ADR-011 explains why.

## Default: no model
Nothing to do. `FARMOS_LLM_PROVIDER` is unset or `none`. `GET /api/v1/intelligence/status` reports
`"mode": "evidence_only"`, and the app says "No language model on this server".

## Enable Ollama on the farm server
1. Install Ollama on the machine that runs the farm server, or on another machine on the farm network. The
   evaluation used the Linux release archive; the GPU libraries are not needed on a CPU-only server.
2. Fetch the model once (about 3.2 GB on disk for `qwen3.5:4b`, Q4_K_M):

   ```bash
   ollama pull qwen3.5:4b
   ```

3. Run it on the loopback interface. Do not expose port 11434 to the internet: Ollama has no authentication.

   ```bash
   OLLAMA_HOST=127.0.0.1:11434 ollama serve
   ```

4. Tell the farm server where it is, then restart the server:

   ```bash
   export FARMOS_LLM_PROVIDER=ollama
   export FARMOS_LLM_URL=http://127.0.0.1:11434
   export FARMOS_LLM_MODEL=qwen3.5:4b
   export FARMOS_LLM_TIMEOUT_S=240
   export FARMOS_LLM_MAX_MODEL_MB=7000   # see "Memory: limits and monitoring" below
   ```

5. Check it: `GET /api/v1/intelligence/status` reports `"available": true` and the model name. The
   Intelligence page shows "Language model: qwen3.5:4b".

## Choosing a model
- `qwen3.5:4b`: the default, and the one evaluated (docs/evaluations/). The Ollama processes peaked at 5.3–6.1 GB of
  resident memory while answering on a 4-CPU server; plan for 8 GB free. An answer took 23–70 s there.
- `qwen3.5:9b`: use it only on suitable hardware, and evaluate it there first. It has **not** been evaluated:
  the development container has 4 CPUs, 15 GB of RAM and no GPU, where a 9B model would take minutes an answer
  and leave too little memory for the farm server. As a planning figure, not a measured one, allow about
  8–10 GB of free RAM, or better a GPU with at least 8 GB.
- Any other Ollama model: set `FARMOS_LLM_MODEL` to its name. Every answer goes through the same checks:
  numbers, dose, claims (cause, diagnosis, action, directive, animal) and citations looked up in the farm. A
  weaker model costs readability, not correctness. Re-run the evaluation before relying on a new model:

  ```bash
  cd backend && python -m app.intelligence.evaluate --out ../docs/evaluations/ai-eval-<model>.json
  ```

## Memory: limits and monitoring (v0.8.32)
The v0.8.31 evaluation saw the model server grow from 4.4 to 9.5 GB over 50 answers. What we found: Ollama's
runner (llama.cpp) keeps saved prompt states ("context checkpoints") per request slot, up to 32 per slot and
around 50 MB each for this hybrid model. That is a cache with a ceiling, not an unbounded leak, but the
ceiling is high, and it is multiplied by the number of parallel slots. The cache is released when the model
is unloaded. This is the reading of the runner's log and of how memory behaved; it has **not** been measured
over days on a farm server.

Set these on the model server (Ollama), then restart it:

```bash
export OLLAMA_NUM_PARALLEL=1        # one request slot: one cache, not four
export OLLAMA_MAX_LOADED_MODELS=1   # never two models in memory
export OLLAMA_KEEP_ALIVE=15m        # unload after 15 minutes unused (also sent with every request)
```

On a systemd server, add a hard ceiling so the model can never starve PostgreSQL. Run
`systemctl edit ollama` and add:

```ini
[Service]
MemoryHigh=7G
MemoryMax=8G
```

Origami's own safeguards (environment of the farm server):

| Variable | Default | Effect |
|---|---|---|
| `FARMOS_LLM_KEEP_ALIVE` | `15m` | sent with every request; the model is unloaded after this long unused |
| `FARMOS_LLM_MIN_FREE_MB` | `1500` | below this much free memory no wording is asked of the model; the answer from the records stands |
| `FARMOS_LLM_MAX_MODEL_MB` | `0` (off) | when the model server on this machine holds more than this, the model is unloaded after the answer (the next question reloads it, a few seconds more) |

For a 16 GB server shared with PostgreSQL, `FARMOS_LLM_MAX_MODEL_MB=7000` is a reasonable start.

**Monitoring.** `GET /api/v1/intelligence/status` now carries `memory`:
- `available_mb` and `total_mb`, from `/proc/meminfo`;
- `model_server_mb`, the resident memory of the Ollama processes;
- `loaded`, which models are in memory and when they unload (Ollama `/api/ps`);
- the limits set, and `warnings` when a limit is crossed.

The machine figures are read only when the model server is on the same machine (`127.0.0.1` or `localhost`).
For a remote model server, watch that machine's own memory.

## Optional: StatsForecast for the milk forecast
The forecast always compares three baselines (the last day, the 7-day mean, the 14-day drift) by a rolling
backtest and uses the one that was least wrong. With the optional package installed, StatsForecast's AutoETS
joins them once a series has 28 days:

```bash
pip install statsforecast
```

It is not in `requirements.txt` because it brings numba, pandas and scipy (several hundred MB) for one more
candidate. With 2.1.1 installed, AutoETS won the backtest on noisy 60- and 90-day series and lost to the naive
forecast on a step drop; its first call took about 1 s (compilation), later calls 8–15 ms. Without it, nothing
changes but the candidate list, which the forecast reports.

## What the model can and cannot do
- It receives the facts the person may see and returns wording. It cannot query the database, call a tool or
  write anything.
- Its text is shown only if:
  - every number in each sentence is in the facts that sentence cites (or, for a sentence citing nothing, in
    the evidence);
  - every cited fact exists and it names no dose;
  - it makes no unsupported claim. An unsupported claim is a cause where the records show only an
    association, a disease no record names, saying it did something, telling someone to approve, release,
    pay or change something, or naming an animal the evidence does not mention.

  Otherwise the person sees the answer from the records. In Arabic (since v0.8.32) the answer from the
  records is always shown first, even when the model's wording passed every check; the model's wording
  follows, marked as secondary. The checks also catch the mistranslations found by hand in the v0.8.31
  evaluation: lameness as "عجز", "عجلات", and a lot code called a farm. The manager can read the rejected text and the
  reason on the question.
- Every read runs in a session the database keeps read-only (PostgreSQL `READ ONLY` transaction, SQLite
  `query_only`). This is enforced by the database, not by the prompt.
- Questions about treating or dosing an animal are never sent to it.

## Turning it off
Unset `FARMOS_LLM_PROVIDER` (or set `none`) and restart. Nothing else changes; past questions stay in the
audit (`ai_interactions`).
