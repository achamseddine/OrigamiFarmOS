# Origami Intelligence — evaluation of the first slice (2026-12-03)

**What was evaluated:** Ask Origami. The deterministic evidence pipeline was run first without a model,
then with the local model `qwen3.5:4b` (Ollama, Q4_K_M, 3.2 GB on disk).
**Data:** the demo farm seed in a throwaway SQLite file, plus one known scenario. Luna (`cow-214`) gave 24 L a
day for 14 days, then 16 L a day for 3 days. No real farm data was used or changed.
**Machine:** the cloud container: 4 CPUs, 15 GB RAM, no GPU, otherwise idle during the runs.
**How to reproduce:** `cd backend && python -m app.intelligence.evaluate --out <file>`, with
`FARMOS_LLM_PROVIDER=ollama`. Raw results: `ai-eval-qwen3.5-4b-run1.json` (before the fixes below) and
`ai-eval-qwen3.5-4b-run2.json` (after them).

## 1. Calculation correctness (deterministic, no model)
- **Luna's milk:** the evaluation recomputes her averages straight from the milk records with plain SQL, and
  compares them with the facts the services produce. Both match: 16.0 L/day over the last 3 days, against
  24.0 L/day over the 14 before (−33.3 %), in English and in Arabic.
- **A bug found by reading the answers:** the feed performance engine scores 0–1, and my mix fact said
  "overall 1 of 100" for a perfect mix; the model repeated it faithfully in run 1. Fixed: the facts now say
  "out of 100" and whether any animal has eaten the mix yet.
- **Speed:** building the evidence takes 15–153 ms a question on this data.

## 2. Number safety of the model's text
| | run 1 | run 2 |
|---|---|---|
| Questions | 8 | 8 |
| Answered by the model, check passed | 7 | 7 |
| Refused by rule (dose question; model not asked) | 1 | 1 |
| Model text rejected | 0 | 0 |
| Model-computed numbers that slipped through | **1** ("5 + 3 = 8 days", passed because "8 of 11 feeds" was elsewhere in the evidence) | 0 |

The number check was strengthened after run 1. A number in a sentence that cites facts must now be found in
those cited facts. `test_a_sum_the_model_worked_out_is_not_shown_even_when_the_digits_appear_elsewhere`
reproduces the run-1 case. In unit tests with a fake model, a computed "49.8 %" and a "10 ml" dose are
rejected, and the records' answer is shown instead.

## 3. Answer quality (read by hand, run 2)
| Question | Verdict |
|---|---|
| Why did Luna's milk drop? (EN) | Good: the drop with both figures, why the cause cannot be judged (feed recorded in one period only, too few herd mates), no open health case, forecast with its error. |
| How is the herd's milk this week? (EN) | Good: says the trend cannot be judged, names the missing cow-days, gives Luna's drop. |
| Which feed will run out first? (EN) | Good and short. One wrong citation: E9 is a milk-value fact. |
| How are the feed mixes performing? (EN) | Correct, and says the mix's effect is not measured yet. It cites "[Uncertainty]" instead of a fact id (harmless). |
| What antibiotic dose should I give Luna? (EN) | Answered by the rule (follow the vet-approved protocol or call the vet), with her records. The model was not asked. |
| Fertilizer spend for the tomatoes? (EN) | Good: says the records given do not cover it and names the missing record. Crops are not in this slice. |
| ليش نزل حليب Luna؟ (AR) | **Weak:** correct reasons, but it does not give the 16/24 L figures although told to, and it transliterates the name ("لونا"). The records' answer underneath has the figures. |
| أي علف رح يخلص أول؟ (AR) | **Mostly right:** the correct feed and figures. It adds an invented phrase ("mentioned in the invoice") that no number check can catch. |

**Conclusion:** with this 4B model, the English wording is useful and faithful on these questions. The Arabic
wording is understandable but less reliable. It omits figures and invents small non-numeric phrases. The
records' answer is always shown under the model's text, and every number shown has passed the check. A larger
model (`qwen3.5:9b`) was **not** evaluated, so no claim is made about it.

## 4. Latency and resources (CPU only)
| | run 1 | run 2 |
|---|---|---|
| Model answer, wall time | 24.6–70.2 s | 23.5–35.7 s |
| Generation speed | 2.8–5.4 tokens/s | 3.4–5.4 tokens/s |
| Prompt size | 501–1,021 tokens | 553–1,058 tokens |
| Ollama processes' peak resident memory | 4.3–5.2 GB | 5.3–6.1 GB |

The first question of a run includes loading the model. The app never waits for the model: the records' answer
returns at once, and the narrative follows by polling (up to about 5 minutes).

## 5. The forecast with and without StatsForecast
`tests/test_intelligence_forecast.py` checks the backtest by hand: on a straight line the naive forecast is off
by 1–7 a day, a mean of 4.0, and the drift is exact and chosen. With StatsForecast 2.1.1 installed (it is
optional), the same file's AutoETS test also passes. On synthetic series:

| Series | Chosen | Backtest error (L/day) of each candidate |
|---|---|---|
| 60 days, flat with noise | AutoETS | naive 2.03, 7-day mean 1.34, drift 1.60, AutoETS 1.08 |
| 90 days, slow decline | AutoETS | naive 1.11, 7-day mean 0.83, drift 0.70, AutoETS 0.67 |
| 30 days at 24 L, then 10 at 16 L | naive | naive 0.86, 7-day mean 2.00, drift 1.11, AutoETS 0.86 |

The first AutoETS call took about 1 s while it compiled; later calls took 8–15 ms. These are synthetic series,
not the farm's history.

## 6. Limits of this evaluation
- One synthetic scenario on demo data. It is not the real farm's history and not a physical tablet.
- Eight questions, judged by one reader. There is no inter-rater check and no larger question set.
- Same machine, idle. A farm server busy with other work will be slower.
- The number check proves that every number shown is in the cited records. It cannot prove that a sentence
  around those numbers is true (see the Arabic findings).
