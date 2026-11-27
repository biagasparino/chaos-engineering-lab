"""Turn experiment results into JSON, Markdown and a one-table summary."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from .models import ExperimentResult, Reading, SloVerdict

VERDICT_ICON = {"passed": "🟢", "failed": "🔴", "aborted": "🟠", "inconclusive": "⚪"}


def _value(reading: Reading, unit: str) -> str:
    if reading.value is None:
        return "no data"
    return f"{reading.value:.2f} %" if unit == "%" else f"{reading.value:.3f} s"


def _objective(verdict: SloVerdict) -> str:
    return f"≥ {verdict.objective} %" if verdict.unit == "%" else f"≤ {verdict.objective} s"


def _result_cell(verdict: SloVerdict) -> str:
    if not verdict.gate:
        return "ℹ️ info"
    return "✅ pass" if verdict.passed else "❌ fail"


def render_markdown(result: ExperimentResult) -> str:
    icon = VERDICT_ICON.get(result.verdict, "⚪")
    phases = result.phases
    lines = [
        f"# {icon} {result.name}: {result.verdict.upper()}",
        "",
        f"**Hypothesis:** {result.hypothesis}",
        "",
        f"**Fault:** {result.chaos_target}",
        "",
        f"**Timeline:** steady {phases.get('steady', 0)}s → chaos {phases.get('chaos', 0)}s "
        f"→ recovery {phases.get('recovery', 0)}s",
        "",
    ]
    if result.slos:
        lines += [
            "| SLO | Objective | Steady | During chaos | Recovery | Burn rate | Budget used "
            "| Result |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for verdict in result.slos:
            burn = "n/a" if verdict.burn_rate is None else f"{verdict.burn_rate:.1f}×"
            budget = (
                "n/a"
                if verdict.budget_consumed_pct is None
                else f"{verdict.budget_consumed_pct:.4f} %"
            )
            lines.append(
                f"| {verdict.name} | {_objective(verdict)} "
                f"| {_value(verdict.steady, verdict.unit)} | {_value(verdict.chaos, verdict.unit)} "
                f"| {_value(verdict.recovery, verdict.unit)} | {burn} | {budget} "
                f"| {_result_cell(verdict)} |"
            )
        lines += [
            "",
            "_Burn rate: 1× = errors arrived exactly as fast as the SLO tolerates. "
            "Budget used: share of the 30-day error budget spent by this experiment._",
            "",
        ]
    if result.reasons:
        lines += ["**Findings**", ""] + [f"- {reason}" for reason in result.reasons] + [""]
    return "\n".join(lines)


def render_summary(results: list[ExperimentResult]) -> str:
    passed = sum(1 for r in results if r.verdict == "passed")
    lines = [
        "# Chaos experiment summary",
        "",
        f"**{passed} of {len(results)} experiments confirmed their hypothesis.**",
        "",
        "| | Experiment | Fault | Worst burn rate | Verdict |",
        "|---|---|---|---|---|",
    ]
    for result in results:
        burns = [v.burn_rate for v in result.slos if v.gate and v.burn_rate is not None]
        worst = f"{max(burns):.1f}×" if burns else "n/a"
        lines.append(
            f"| {VERDICT_ICON.get(result.verdict, '⚪')} | {result.name} | {result.chaos_target} "
            f"| {worst} | {result.verdict} |"
        )
    failing = [r for r in results if r.verdict != "passed"]
    if failing:
        lines += ["", "## What to look at", ""]
        for result in failing:
            lines.append(f"**{result.name}** ({result.verdict})")
            lines += [f"- {reason}" for reason in result.reasons] or ["- no details recorded"]
            lines.append("")
    return "\n".join(lines) + "\n"


def write_reports(results: list[ExperimentResult], directory: Path) -> list[Path]:
    directory.mkdir(parents=True, exist_ok=True)
    written = []
    for result in results:
        json_path = directory / f"{result.name}.json"
        json_path.write_text(json.dumps(asdict(result), indent=2), encoding="utf-8")
        md_path = directory / f"{result.name}.md"
        md_path.write_text(render_markdown(result), encoding="utf-8")
        written += [json_path, md_path]
    summary = directory / "summary.md"
    summary.write_text(render_summary(results), encoding="utf-8")
    written.append(summary)
    return written


def _reading(data: dict) -> Reading:
    return Reading(**data)


def load_results(directory: Path) -> list[ExperimentResult]:
    results = []
    for path in sorted(directory.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        slos = [
            SloVerdict(
                **{
                    **item,
                    "steady": _reading(item["steady"]),
                    "chaos": _reading(item["chaos"]),
                    "recovery": _reading(item["recovery"]),
                }
            )
            for item in data.pop("slos", [])
        ]
        results.append(ExperimentResult(**data, slos=slos))
    return results
