"""Daily forecasts from simple statistical baselines, chosen by backtest.

The series is a calendar: one slot per farm day, None where the day has no
complete record. A missing day is never zero and never squeezed out — the
days on either side of a gap stay as far apart as they were.

    candidates   naive (the last recorded day), mean of the recorded days
                 among the last 7, a linear drift fitted on the recorded
                 days among the last 14 at their calendar positions, and —
                 when the optional StatsForecast package is installed —
                 AutoETS on the latest unbroken run of days only (it needs
                 evenly spaced observations), when that run is 4 weeks long
    backtest     rolling origin: each candidate forecasts the next h days
                 from several past cut-offs; it is scored only on the days
                 that were recorded. A cut-off counts only when there is
                 enough just before it (3 of the 7 days) and at least one
                 recorded day after it, the same cut-offs for every candidate
    range        the backtest's own errors give the plain range around the
                 forecast ("±x a day, from how far these forecasts were off
                 on the last n weeks") — no invented confidence

Too short, too gappy or too stale a series gets no forecast and says why
(`why_not`).
"""
from __future__ import annotations

from dataclasses import dataclass
from statistics import mean

MIN_POINTS = 14
HORIZON = 7
ORIGINS = 4


@dataclass
class Forecast:
    method: str
    horizon: int
    values: list[float]
    mae: float | None
    mape: float | None
    error_range: float | None
    backtest_origins: int
    candidates: dict[str, float | None]
    points: int              # recorded days used
    calendar_days: int = 0   # days in the history, recorded or not
    gaps: int = 0            # days without a complete record, left out (not zero)
    unbroken_days: int = 0   # the latest run of recorded days


def why_not(y: list[float | None], h: int = HORIZON) -> str | None:
    """Why [y] gets no forecast, in plain words; None when it can have one."""
    obs = sum(v is not None for v in y)
    if obs < MIN_POINTS:
        return f"A forecast needs at least {MIN_POINTS} recorded days; there are {obs}."
    if sum(v is not None for v in y[-7:]) < 3:
        return "Fewer than 3 of the last 7 days are recorded: too little recent history to forecast from."
    if not cutoffs(y, h):
        return "The gaps leave no past week to test a forecast against."
    return None


def _observed(y: list[float | None]) -> list[tuple[int, float]]:
    return [(i, v) for i, v in enumerate(y) if v is not None]


def _naive(y: list[float | None], h: int) -> list[float]:
    obs = _observed(y)
    if not obs:
        raise ValueError("no recorded day")
    return [obs[-1][1]] * h


def _mean7(y: list[float | None], h: int) -> list[float]:
    w = [v for v in y[-7:] if v is not None]
    if not w:
        raise ValueError("no recorded day in the last 7")
    return [sum(w) / len(w)] * h


def _drift(y: list[float | None], h: int) -> list[float]:
    """Least squares on the recorded days of the last 14, at their calendar positions."""
    n = min(len(y), 14)
    pts = [(i, v) for i, v in enumerate(y[-n:]) if v is not None]
    if len(pts) < 3:
        return _naive(y, h)
    xs, vs = [p[0] for p in pts], [p[1] for p in pts]
    mx, my = mean(xs), mean(vs)
    den = sum((x - mx) ** 2 for x in xs)
    slope = sum((x - mx) * (v - my) for x, v in pts) / den if den else 0.0
    return [max(my + slope * (n - 1 + i + 1 - mx), 0.0) for i in range(h)]


def tail_run(y: list[float | None]) -> list[float]:
    """The latest unbroken run of recorded days (ending at the last recorded day)."""
    run: list[float] = []
    for v in reversed(y):
        if v is None:
            if run:
                break
            continue
        run.append(v)
    return run[::-1]


def _ets(y: list[float | None], h: int) -> list[float]:
    import numpy as np  # optional dependency
    from statsforecast.models import AutoETS

    run = tail_run(y)
    if len(run) < 7:
        raise ValueError("AutoETS needs an unbroken run of at least 7 days")
    lead = len(y) - (max(i for i, v in enumerate(y) if v is not None) + 1)  # empty days after the run
    m = AutoETS(season_length=1)
    out = [float(v) for v in m.forecast(y=np.asarray(run, dtype=float), h=h + lead)["mean"]]
    return [max(v, 0.0) for v in out[lead:]]


def _statsforecast_available() -> bool:
    try:
        import statsforecast  # noqa: F401
    except Exception:  # noqa: BLE001
        return False
    return True


def candidates(n: int) -> dict:
    """[n] is the length of the latest unbroken run of recorded days."""
    out = {"naive": _naive, "mean_7d": _mean7, "drift_14d": _drift}
    if n >= 28 and _statsforecast_available():
        out["auto_ets"] = _ets
    return out


def cutoffs(y: list[float | None], h: int = HORIZON, origins: int = ORIGINS) -> list[int]:
    """The backtest's cut-offs: enough recorded before (7 in all, 3 in the last week), something recorded after."""
    out = []
    for k in range(origins, 0, -1):
        cut = len(y) - k * h
        if cut < 7:
            continue
        before = y[:cut]
        if sum(v is not None for v in before) < 7 or sum(v is not None for v in before[-7:]) < 3:
            continue
        if not any(v is not None for v in y[cut:cut + h]):
            continue
        out.append(cut)
    return out


def backtest(y: list[float | None], fn, h: int = HORIZON, origins: int = ORIGINS) -> tuple[float | None, float | None, list[float]]:
    errs, pct = [], []
    for cut in cutoffs(y, h, origins):
        pred = fn(y[:cut], h)
        for p, a in zip(pred, y[cut:cut + h]):
            if a is None:  # an unrecorded day is not scored, in either direction
                continue
            errs.append(abs(p - a))
            if a:
                pct.append(abs(p - a) / abs(a) * 100)
    if not errs:
        return None, None, []
    return sum(errs) / len(errs), (sum(pct) / len(pct) if pct else None), errs


def forecast(y: list[float | None], h: int = HORIZON) -> Forecast | None:
    """The next [h] days after the last slot of the calendar [y] (None = no complete record that day)."""
    if why_not(y, h):
        return None
    scores: dict[str, tuple[float | None, float | None, list[float]]] = {}
    run = len(tail_run(y)) if y and y[-1] is not None else 0
    fns = candidates(run)
    for name, fn in fns.items():
        try:
            scores[name] = backtest(y, fn, h)
        except Exception:  # noqa: BLE001 - a candidate that fails is left out, never guessed
            scores[name] = (None, None, [])
    ranked = sorted((s[0], name) for name, s in scores.items() if s[0] is not None)
    if not ranked:
        return None
    best = ranked[0][1]
    mae, mape, errs = scores[best]
    errs = sorted(errs)
    p80 = errs[min(int(len(errs) * 0.8), len(errs) - 1)] if errs else None
    values = [round(v, 2) for v in fns[best](y, h)]
    observed = sum(v is not None for v in y)
    return Forecast(method=best, horizon=h, values=values, mae=round(mae, 2) if mae is not None else None,
                    mape=round(mape, 1) if mape is not None else None, error_range=round(p80, 2) if p80 is not None else None,
                    backtest_origins=len(cutoffs(y, h)),
                    candidates={n: (round(s[0], 2) if s[0] is not None else None) for n, s in scores.items()}, points=observed,
                    calendar_days=len(y), gaps=len(y) - observed, unbroken_days=len(tail_run(y)))
