"""Plain data classes shared by the loader, the engine and the report."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class SloDef:
    """A service level objective and the PromQL needed to measure it.

    kind "ratio":    good / total, expressed in percent, objective is a minimum (e.g. 99.5)
    kind "quantile": a latency in seconds, objective is a maximum (e.g. 0.8)
    PromQL may use the token __WINDOW__, replaced by the length of the phase being judged.
    """

    name: str
    description: str
    kind: str
    objective: float
    good: str | None = None
    total: str | None = None
    query: str | None = None
    period_days: int = 30

    @property
    def unit(self) -> str:
        return "%" if self.kind == "ratio" else "s"


@dataclass(frozen=True)
class SloGate:
    """How one SLO is used by one experiment."""

    name: str
    gate: bool = True  # False = reported, but does not decide pass/fail
    objective: float | None = None  # optional per-experiment override


@dataclass(frozen=True)
class Phases:
    steady: int
    chaos: int
    recovery: int


@dataclass(frozen=True)
class ChaosAction:
    type: str  # "manifest" (Chaos Mesh object) or "script" (anything else, e.g. node failure)
    file: str | None = None
    kind: str | None = None
    name: str | None = None
    inject: tuple[str, ...] = ()
    recover: tuple[str, ...] = ()


@dataclass(frozen=True)
class Experiment:
    name: str
    description: str
    hypothesis: str
    chaos: ChaosAction
    phases: Phases
    slos: tuple[SloGate, ...]
    namespace: str = "chaos-lab"
    abort_error_ratio: float = 0.5
    tags: tuple[str, ...] = ()


@dataclass
class Reading:
    value: float | None  # percent (ratio) or seconds (quantile); None = no data
    passed: bool | None  # None = could not be judged
    error_ratio: float | None = None  # ratio SLIs only


@dataclass
class SloVerdict:
    name: str
    description: str
    unit: str
    objective: float
    gate: bool
    steady: Reading
    chaos: Reading
    recovery: Reading
    burn_rate: float | None = None
    budget_consumed_pct: float | None = None
    passed: bool | None = None  # only meaningful when gate is True


@dataclass
class ExperimentResult:
    name: str
    description: str
    hypothesis: str
    verdict: str  # passed | failed | aborted | inconclusive
    reasons: list[str] = field(default_factory=list)
    slos: list[SloVerdict] = field(default_factory=list)
    started_at: float = 0.0
    finished_at: float = 0.0
    phases: dict[str, int] = field(default_factory=dict)
    chaos_target: str = ""
