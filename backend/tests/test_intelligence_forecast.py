"""The milk forecast: baselines chosen by a rolling backtest, its range from the backtest's own errors."""
import pytest

from app.intelligence import forecast as fc


def test_too_short_a_series_gets_no_forecast():
    assert fc.forecast([24.0] * (fc.MIN_POINTS - 1)) is None


def test_the_backtest_error_is_the_mean_of_the_known_days_errors():
    # A line 0, 1, 2, … : from each cut-off the naive forecast repeats the last day, so over the next 7 days it is
    # off by 1, 2, … 7 — a mean of 4 at every one of the 4 cut-offs.
    y = [float(i) for i in range(35)]
    mae, _mape, errs = fc.backtest(y, fc._naive)
    assert len(errs) == 4 * 7
    assert mae == pytest.approx(4.0)


def test_the_candidate_with_the_lowest_backtest_error_is_used(monkeypatch):
    monkeypatch.setattr(fc, "_statsforecast_available", lambda: False)
    y = [float(10 + i) for i in range(35)]  # a straight rise: the drift is exact, the others lag
    f = fc.forecast(y)
    assert f.method == "drift_14d"
    assert f.mae == 0.0 and f.error_range == 0.0
    assert f.values == [45.0, 46.0, 47.0, 48.0, 49.0, 50.0, 51.0]
    assert set(f.candidates) == {"naive", "mean_7d", "drift_14d"}
    assert f.candidates["naive"] == 4.0
    assert f.backtest_origins == 4 and f.points == 35


def test_a_falling_series_is_never_forecast_below_zero(monkeypatch):
    monkeypatch.setattr(fc, "_statsforecast_available", lambda: False)
    f = fc.forecast([float(max(20 - 2 * i, 0)) for i in range(20)])
    assert all(v >= 0 for v in f.values)


def test_without_statsforecast_only_the_baselines_compete(monkeypatch):
    monkeypatch.setattr(fc, "_statsforecast_available", lambda: False)
    assert set(fc.candidates(90)) == {"naive", "mean_7d", "drift_14d"}


def test_statsforecast_joins_only_with_four_weeks_of_history(monkeypatch):
    monkeypatch.setattr(fc, "_statsforecast_available", lambda: True)
    assert "auto_ets" not in fc.candidates(27)
    assert "auto_ets" in fc.candidates(28)


def test_a_candidate_that_fails_is_left_out_not_guessed(monkeypatch):
    def broken(_y, _h):
        raise RuntimeError("model failed")

    monkeypatch.setattr(fc, "candidates", lambda n: {"naive": fc._naive, "auto_ets": broken})
    f = fc.forecast([24.0] * 30)
    assert f.method == "naive"
    assert f.candidates["auto_ets"] is None


def test_auto_ets_competes_when_statsforecast_is_installed():
    """Runs only where the optional package is installed (docs/AI-LOCAL-MODEL.md)."""
    pytest.importorskip("statsforecast")
    import random

    rnd = random.Random(7)
    y = [30 - 0.08 * i + rnd.gauss(0, 1.0) for i in range(90)]
    f = fc.forecast(y)
    assert "auto_ets" in f.candidates and f.candidates["auto_ets"] is not None
    assert f.mae == min(v for v in f.candidates.values() if v is not None)
