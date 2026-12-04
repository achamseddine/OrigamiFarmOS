"""Daily forecasts from simple statistical baselines, chosen by backtest.

    candidates   naive (the last day), mean of the last 7 days, a linear
                 drift over the last 14, and — when the optional
                 StatsForecast package is installed and the series is long
                 enough — AutoETS
    backtest     rolling origin: each candidate forecasts the next h days
                 from several past cut-offs; the one with the lowest mean
                 absolute error on those known days is used
    range        the backtest's own errors give the plain range around the
                 forecast ("±x a day, from how far these forecasts were off
                 on the last n weeks") — no invented confidence

Too short a series gets no forecast and says why.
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
    points: int


def _naive(y: list[float], h: int) -> list[float]:
    return [y[-1]] * h


def _mean7(y: list[float], h: int) -> list[float]:
    w = y[-7:]
    return [sum(w) / len(w)] * h


def _drift(y: list[float], h: int) -> list[float]:
    w = y[-14:]
    n = len(w)
    if n < 3:
        return _naive(y, h)
    xs = list(range(n))
    mx, my = mean(xs), mean(w)
    den = sum((x - mx) ** 2 for x in xs)
    slope = sum((x - mx) * (v - my) for x, v in zip(xs, w)) / den if den else 0.0
    last = my + slope * (n - 1 - mx)
    return [max(last + slope * (i + 1), 0.0) for i in range(h)]


def _ets(y: list[float], h: int) -> list[float]:
    import numpy as np  # optional dependency
    from statsforecast.models import AutoETS

    m = AutoETS(season_length=1)
    return [float(v) for v in m.forecast(y=np.asarray(y, dtype=float), h=h)["mean"]]


def _statsforecast_available() -> bool:
    try:
        import statsforecast  # noqa: F401
    except Exception:  # noqa: BLE001
        return False
    return True


def candidates(n: int) -> dict:
    out = {"naive": _naive, "mean_7d": _mean7, "drift_14d": _drift}
    if n >= 28 and _statsforecast_available():
        out["auto_ets"] = _ets
    return out


def backtest(y: list[float], fn, h: int = HORIZON, origins: int = ORIGINS) -> tuple[float | None, float | None, list[float]]:
    errs, pct = [], []
    for k in range(origins, 0, -1):
        cut = len(y) - k * h
        if cut < 7:
            continue
        pred = fn(y[:cut], h)
        actual = y[cut:cut + h]
        for p, a in zip(pred, actual):
            errs.append(abs(p - a))
            if a:
                pct.append(abs(p - a) / abs(a) * 100)
    if not errs:
        return None, None, []
    return sum(errs) / len(errs), (sum(pct) / len(pct) if pct else None), errs


def forecast(y: list[float], h: int = HORIZON) -> Forecast | None:
    if len(y) < MIN_POINTS:
        return None
    scores: dict[str, tuple[float | None, float | None, list[float]]] = {}
    fns = candidates(len(y))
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
    return Forecast(method=best, horizon=h, values=values, mae=round(mae, 2) if mae is not None else None,
                    mape=round(mape, 1) if mape is not None else None, error_range=round(p80, 2) if p80 is not None else None,
                    backtest_origins=sum(1 for k in range(ORIGINS, 0, -1) if len(y) - k * h >= 7),
                    candidates={n: (round(s[0], 2) if s[0] is not None else None) for n, s in scores.items()}, points=len(y))
