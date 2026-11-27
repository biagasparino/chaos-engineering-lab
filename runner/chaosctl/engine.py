"""The experiment engine: steady state -> inject -> observe -> recover -> judge.

Principles encoded here (they are the point of the project):
  1. Never inject into an unhealthy system: if the steady state is not met, do nothing.
  2. Never leave the fault running: recovery sits in a `finally`.
  3. Stop early if the blast radius is bigger than planned (automatic abort).
  4. Judge against SLOs, not against a feeling.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path

from .kube import Kube, KubeError
from .models import Experiment, ExperimentResult, Reading, SloDef, SloVerdict
from .slo import Queryable, budget_consumed_pct, burn_rate, evaluate

MIN_PHASE_SECONDS = 10


class ChaosRunner:
    def __init__(
        self,
        *,
        prom: Queryable,
        kube: Kube,
        slos: dict[str, SloDef],
        root: Path,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
        poll_interval: float = 10.0,
        abort_window: float = 30.0,
        log: Callable[[str], None] = print,
    ) -> None:
        self.prom = prom
        self.kube = kube
        self.slos = slos
        self.root = root
        self.clock = clock
        self.sleep = sleep
        self.poll_interval = poll_interval
        self.abort_window = abort_window
        self.log = log

    # ------------------------------------------------------------------ public
    def run(self, exp: Experiment, scale: float = 1.0) -> ExperimentResult:
        steady_s, chaos_s, recovery_s = (
            max(MIN_PHASE_SECONDS, round(value * scale))
            for value in (exp.phases.steady, exp.phases.chaos, exp.phases.recovery)
        )
        result = ExperimentResult(
            name=exp.name,
            description=exp.description,
            hypothesis=exp.hypothesis,
            verdict="inconclusive",
            started_at=self.clock(),
            phases={"steady": steady_s, "chaos": chaos_s, "recovery": recovery_s},
            chaos_target=self._describe(exp),
        )
        self.log(f"[{exp.name}] hypothesis: {exp.hypothesis}")

        # Guard rail 1: only labelled namespaces may receive chaos.
        if not self.kube.namespace_allowed(exp.namespace):
            result.reasons.append(
                f"namespace '{exp.namespace}' is not labelled chaos-lab/allowed=true; "
                "nothing injected"
            )
            return self._finish(result)

        # Phase 1: steady state. If the system is already unhealthy, the experiment proves nothing.
        self.log(f"[{exp.name}] phase 1/3 steady state ({steady_s}s)")
        started = self.clock()
        self.sleep(steady_s)
        steady = self._measure(exp, self.clock() - started, self.clock())
        unhealthy = self._unmet(exp, steady, "steady state")
        if unhealthy:
            result.reasons.extend(unhealthy)
            result.reasons.append("steady state not met; fault was NOT injected")
            return self._finish(result)

        # Phase 2: inject, watch for blast-radius violations, always recover.
        self.log(f"[{exp.name}] phase 2/3 injecting fault ({chaos_s}s)")
        abort_reason = None
        chaos_started = self.clock()
        try:
            self._inject(exp)
            chaos_started = self.clock()
            while self.clock() - chaos_started < chaos_s:
                remaining = chaos_s - (self.clock() - chaos_started)
                self.sleep(max(1.0, min(self.poll_interval, remaining)))
                abort_reason = self._check_abort(exp)
                if abort_reason:
                    self.log(f"[{exp.name}] ABORT: {abort_reason}")
                    break
        finally:
            try:
                self._recover(exp)
            except KubeError as exc:
                result.reasons.append(f"RECOVERY FAILED, clean up by hand: {exc}")
        chaos_ended = self.clock()
        chaos = self._measure(exp, chaos_ended - chaos_started, chaos_ended)

        # Phase 3: recovery. Judge only the second half, once things have had time to settle.
        self.log(f"[{exp.name}] phase 3/3 recovery ({recovery_s}s)")
        self.sleep(recovery_s)
        recovery = self._measure(exp, recovery_s / 2, self.clock())

        result.slos = self._verdicts(exp, steady, chaos, recovery, chaos_ended - chaos_started)
        if abort_reason:
            result.verdict = "aborted"
            result.reasons.append(abort_reason)
        else:
            self._judge(result)
        return self._finish(result)

    # --------------------------------------------------------------- internals
    def _describe(self, exp: Experiment) -> str:
        action = exp.chaos
        if action.type == "manifest":
            return f"{action.kind}/{action.name} in namespace {exp.namespace}"
        return f"script: {' '.join(action.inject)}"

    def _inject(self, exp: Experiment) -> None:
        action = exp.chaos
        if action.type == "manifest":
            self.kube.apply(str(self.root / (action.file or "")))
        else:
            self.kube.exec(action.inject)

    def _recover(self, exp: Experiment) -> None:
        action = exp.chaos
        if action.type == "manifest":
            self.kube.delete(str(self.root / (action.file or "")))
        else:
            self.kube.exec(action.recover)

    def _measure(self, exp: Experiment, window: float, at: float) -> dict[str, Reading]:
        return {
            gate.name: evaluate(self.slos[gate.name], self.prom, window, at, gate.objective)
            for gate in exp.slos
        }

    def _unmet(self, exp: Experiment, readings: dict[str, Reading], label: str) -> list[str]:
        problems = []
        for gate in exp.slos:
            if not gate.gate:
                continue
            reading = readings[gate.name]
            if reading.passed is None:
                problems.append(
                    f"{label}: no data for SLO '{gate.name}' (is the load generator running?)"
                )
            elif not reading.passed:
                problems.append(
                    f"{label}: SLO '{gate.name}' already violated ({reading.value:.3f})"
                )
        return problems

    def _check_abort(self, exp: Experiment) -> str | None:
        """Blast-radius control: stop if user-visible errors exceed the planned ceiling."""
        for gate in exp.slos:
            slo = self.slos[gate.name]
            if gate.gate and slo.kind == "ratio":
                reading = evaluate(slo, self.prom, self.abort_window, self.clock())
                if reading.error_ratio is not None and reading.error_ratio > exp.abort_error_ratio:
                    return (
                        f"error ratio {reading.error_ratio:.0%} exceeded the abort threshold "
                        f"{exp.abort_error_ratio:.0%}; fault removed early"
                    )
                return None
        return None

    def _verdicts(
        self,
        exp: Experiment,
        steady: dict[str, Reading],
        chaos: dict[str, Reading],
        recovery: dict[str, Reading],
        chaos_seconds: float,
    ) -> list[SloVerdict]:
        verdicts = []
        for gate in exp.slos:
            slo = self.slos[gate.name]
            objective = slo.objective if gate.objective is None else gate.objective
            during = chaos[gate.name]
            verdict = SloVerdict(
                name=slo.name,
                description=slo.description,
                unit=slo.unit,
                objective=objective,
                gate=gate.gate,
                steady=steady[gate.name],
                chaos=during,
                recovery=recovery[gate.name],
            )
            if slo.kind == "ratio" and during.error_ratio is not None:
                verdict.burn_rate = burn_rate(during.error_ratio, objective)
                verdict.budget_consumed_pct = budget_consumed_pct(
                    during.error_ratio, chaos_seconds, objective, slo.period_days
                )
            if gate.gate:
                verdict.passed = during.passed is True and recovery[gate.name].passed is True
            verdicts.append(verdict)
        return verdicts

    def _judge(self, result: ExperimentResult) -> None:
        failures = []
        for verdict in result.slos:
            if not verdict.gate or verdict.passed:
                continue
            if verdict.chaos.passed is not True:
                shown = "no data" if verdict.chaos.value is None else f"{verdict.chaos.value:.3f}"
                failures.append(
                    f"{verdict.name}: {shown}{verdict.unit} during chaos "
                    f"(objective {verdict.objective}{verdict.unit})"
                )
            elif verdict.recovery.passed is not True:
                failures.append(f"{verdict.name}: did not recover to its objective after the fault")
        result.reasons.extend(failures)
        has_recovery_failure = any("RECOVERY FAILED" in reason for reason in result.reasons)
        result.verdict = "failed" if failures or has_recovery_failure else "passed"

    def _finish(self, result: ExperimentResult) -> ExperimentResult:
        result.finished_at = self.clock()
        self.log(f"[{result.name}] verdict: {result.verdict.upper()}")
        return result
