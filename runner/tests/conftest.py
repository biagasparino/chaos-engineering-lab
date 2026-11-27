"""A fake world: clock, Prometheus and kubectl that react to the fault being injected."""

from __future__ import annotations

from pathlib import Path

import pytest

from chaosctl.engine import ChaosRunner
from chaosctl.kube import KubeError
from chaosctl.models import ChaosAction, Experiment, Phases, SloDef, SloGate

HEALTHY = {"good": 1000.0, "total": 1000.0, "p95": 0.20}


class World:
    def __init__(self, chaos=None, recovered=None, steady=None):
        self.now = 1_000_000.0
        self.values = {
            "steady": steady or dict(HEALTHY),
            "chaos": chaos or dict(HEALTHY),
            "recovered": recovered or dict(HEALTHY),
        }
        self.injected_at: float | None = None
        self.recovered_at: float | None = None
        self.calls: list[str] = []

    # clock
    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds

    def phase(self, at: float) -> str:
        if self.injected_at is None or at <= self.injected_at:
            return "steady"
        if self.recovered_at is None or at <= self.recovered_at:
            return "chaos"
        return "recovered"

    # prometheus
    def query(self, expr: str, at: float | None = None) -> float | None:
        values = self.values[self.phase(at if at is not None else self.now)]
        for key in ("good", "total", "p95"):
            if expr.startswith(key):
                return values.get(key)
        raise AssertionError(f"unexpected query {expr}")


class FakeKube:
    def __init__(self, world: World, allowed: bool = True, fail_inject=False, fail_recover=False):
        self.world = world
        self.allowed = allowed
        self.fail_inject = fail_inject
        self.fail_recover = fail_recover

    def namespace_allowed(self, namespace: str) -> bool:
        self.world.calls.append(f"guard:{namespace}")
        return self.allowed

    def apply(self, path: str) -> None:
        self.world.calls.append("apply")
        self.world.injected_at = self.world.now
        if self.fail_inject:
            raise KubeError("apply failed")

    def delete(self, path: str) -> None:
        self.world.calls.append("delete")
        self.world.recovered_at = self.world.now
        if self.fail_recover:
            raise KubeError("delete failed")

    def exec(self, argv) -> None:
        self.world.calls.append("exec:" + " ".join(argv))
        if "inject" in argv:
            self.world.injected_at = self.world.now
        else:
            self.world.recovered_at = self.world.now


SLOS = {
    "availability": SloDef(
        name="availability",
        description="requests that succeed",
        kind="ratio",
        objective=99.5,
        good="good(__WINDOW__)",
        total="total(__WINDOW__)",
    ),
    "latency-p95": SloDef(
        name="latency-p95",
        description="95th percentile latency",
        kind="quantile",
        objective=0.8,
        query="p95(__WINDOW__)",
    ),
}


def make_experiment(**overrides) -> Experiment:
    base = dict(
        name="demo",
        description="demo experiment",
        hypothesis="the system survives the fault",
        chaos=ChaosAction(
            type="manifest", file="chaos/manifests/demo.yaml", kind="PodChaos", name="x"
        ),
        phases=Phases(steady=60, chaos=120, recovery=60),
        slos=(SloGate("availability"), SloGate("latency-p95")),
        namespace="chaos-lab",
        abort_error_ratio=0.5,
    )
    base.update(overrides)
    return Experiment(**base)


def make_runner(world: World, kube: FakeKube) -> ChaosRunner:
    return ChaosRunner(
        prom=world,
        kube=kube,
        slos=SLOS,
        root=Path("/repo"),
        clock=world.clock,
        sleep=world.sleep,
        poll_interval=10,
        log=lambda _message: None,
    )


@pytest.fixture()
def world():
    return World()
