import pytest

from chaosctl.slo import budget_consumed_pct, burn_rate, evaluate, render

from .conftest import SLOS, World


def test_render_replaces_the_window_token():
    assert render("rate(x[__WINDOW__])", 120) == "rate(x[120s])"
    assert render("rate(x[__WINDOW__])", 0.2) == "rate(x[1s])"


def test_ratio_slo_passes_when_enough_requests_are_good():
    world = World(steady={"good": 998, "total": 1000, "p95": 0.1})
    reading = evaluate(SLOS["availability"], world, 60, world.now)
    assert reading.value == pytest.approx(99.8)
    assert reading.passed is True
    assert reading.error_ratio == pytest.approx(0.002)


def test_ratio_slo_fails_below_the_objective():
    world = World(steady={"good": 990, "total": 1000, "p95": 0.1})
    assert evaluate(SLOS["availability"], world, 60, world.now).passed is False


def test_ratio_is_clamped_because_increase_can_overshoot():
    world = World(steady={"good": 1003, "total": 1000, "p95": 0.1})
    reading = evaluate(SLOS["availability"], world, 60, world.now)
    assert reading.value == 100.0
    assert reading.error_ratio == 0.0


def test_no_traffic_means_no_verdict_not_a_pass():
    world = World(steady={"good": 0, "total": 0, "p95": 0.1})
    reading = evaluate(SLOS["availability"], world, 60, world.now)
    assert reading.passed is None and reading.value is None


def test_missing_metric_means_no_verdict():
    world = World(steady={"p95": None, "good": None, "total": None})
    assert evaluate(SLOS["latency-p95"], world, 60, world.now).passed is None


def test_latency_slo_is_a_maximum():
    world = World(steady={"good": 1, "total": 1, "p95": 0.9})
    assert evaluate(SLOS["latency-p95"], world, 60, world.now).passed is False
    assert evaluate(SLOS["latency-p95"], world, 60, world.now, objective=1.0).passed is True


def test_burn_rate():
    assert burn_rate(0.01, 99.5) == pytest.approx(2.0)   # 1% errors vs 0.5% allowed
    assert burn_rate(0.005, 99.5) == pytest.approx(1.0)  # exactly at the tolerated pace
    assert burn_rate(0.0, 99.5) == 0.0
    assert burn_rate(0.1, 100.0) is None                 # a 100% SLO has no budget


def test_budget_consumed_matches_hand_calculation():
    # 1% errors for 120s = 1.2s of outage-equivalent.
    # 99.5% over 30 days allows 30*86400*0.005 = 12960s.
    assert budget_consumed_pct(0.01, 120, 99.5, 30) == pytest.approx(1.2 / 12960 * 100)
