"""Evaluate SLIs against objectives and translate failures into error-budget terms."""

from __future__ import annotations

from typing import Protocol

from .models import Reading, SloDef

WINDOW_TOKEN = "__WINDOW__"


class Queryable(Protocol):
    def query(self, expr: str, at: float | None = None) -> float | None: ...


def render(query: str, window_seconds: float) -> str:
    return query.replace(WINDOW_TOKEN, f"{max(int(window_seconds), 1)}s")


def evaluate(
    slo: SloDef,
    prom: Queryable,
    window_seconds: float,
    at: float,
    objective: float | None = None,
) -> Reading:
    """Measure one SLO over the last `window_seconds` ending at `at`."""
    target = slo.objective if objective is None else objective

    if slo.kind == "ratio":
        good = prom.query(render(slo.good or "", window_seconds), at)
        total = prom.query(render(slo.total or "", window_seconds), at)
        if good is None or total is None or total <= 0:
            return Reading(value=None, passed=None)
        ratio = min(good / total, 1.0)  # increase() extrapolates, so clamp
        return Reading(value=ratio * 100, passed=ratio * 100 >= target, error_ratio=1 - ratio)

    value = prom.query(render(slo.query or "", window_seconds), at)
    if value is None:
        return Reading(value=None, passed=None)
    return Reading(value=value, passed=value <= target)


def burn_rate(error_ratio: float, objective_pct: float) -> float | None:
    """How many times faster than 'allowed' the error budget was being spent.

    1.0 means errors arrived exactly at the rate the SLO tolerates; 10 means ten times faster.
    """
    allowed = (100.0 - objective_pct) / 100.0
    if allowed <= 0:
        return None
    return error_ratio / allowed


def budget_consumed_pct(
    error_ratio: float, seconds: float, objective_pct: float, period_days: int
) -> float | None:
    """Share of the whole period's error budget spent by this experiment.

    Treats `error_ratio * seconds` as seconds of full outage and compares it with the
    seconds of outage the SLO allows over `period_days`.
    """
    allowed_seconds = period_days * 86400 * (100.0 - objective_pct) / 100.0
    if allowed_seconds <= 0:
        return None
    return 100.0 * (error_ratio * seconds) / allowed_seconds
