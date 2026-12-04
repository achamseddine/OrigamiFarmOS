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

  Otherwise the person sees the answer from the records. The manager can read the rejected text and the
  reason on the question.
- Every read runs in a session the database keeps read-only (PostgreSQL `READ ONLY` transaction, SQLite
  `query_only`). This is enforced by the database, not by the prompt.
- Questions about treating or dosing an animal are never sent to it.

## Turning it off
Unset `FARMOS_LLM_PROVIDER` (or set `none`) and restart. Nothing else changes; past questions stay in the
audit (`ai_interactions`).
