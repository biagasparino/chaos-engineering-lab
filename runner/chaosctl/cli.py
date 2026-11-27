"""Command line interface: list, validate, run, summarize."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .engine import ChaosRunner
from .kube import Kube
from .loader import SpecError, load_experiments, load_slos, validate
from .prom import PromClient, PromError
from .report import load_results, render_summary, write_reports


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="chaosctl", description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="repository root")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="list the available experiments")
    sub.add_parser("validate", help="check specs, SLOs and Chaos Mesh manifests agree")

    run = sub.add_parser("run", help="run experiments and judge them against SLOs")
    run.add_argument("names", nargs="*", help="experiment names (default: use --all)")
    run.add_argument("--all", action="store_true", help="run every experiment")
    run.add_argument(
        "--prom-url", default=os.getenv("PROMETHEUS_URL", "http://localhost:9090")
    )
    run.add_argument("--report-dir", type=Path, default=Path("reports"))
    run.add_argument("--duration-scale", type=float, default=1.0, help="shrink or stretch phases")
    run.add_argument("--dry-run", action="store_true", help="print the plan, touch nothing")
    run.add_argument("--fail-on-breach", action="store_true", help="exit 1 unless all pass")

    summary = sub.add_parser("summarize", help="merge JSON reports into one summary")
    summary.add_argument("--report-dir", type=Path, default=Path("reports"))
    summary.add_argument("--output", type=Path, default=None)
    return parser


def _select(experiments: dict, names: list[str], run_all: bool) -> list:
    if run_all:
        return list(experiments.values())
    missing = [name for name in names if name not in experiments]
    if missing:
        raise SpecError(f"unknown experiment(s): {', '.join(missing)}")
    return [experiments[name] for name in names]


def _plan(exp, scale: float) -> str:
    gates = ", ".join(f"{g.name}{'' if g.gate else ' (info)'}" for g in exp.slos)
    p = exp.phases
    return (
        f"- {exp.name}: {exp.chaos.kind or 'script'} | steady {p.steady * scale:.0f}s, "
        f"chaos {p.chaos * scale:.0f}s, recovery {p.recovery * scale:.0f}s | SLOs: {gates}\n"
        f"    hypothesis: {exp.hypothesis}"
    )


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    root: Path = args.root

    try:
        if args.command == "validate":
            problems = validate(root)
            for problem in problems:
                print(f"ERROR: {problem}")
            if not problems:
                print("OK: experiments, SLOs and manifests are consistent")
            return 1 if problems else 0

        slos = load_slos(root / "slo" / "slos.yaml")
        experiments = load_experiments(root / "experiments")

        if args.command == "list":
            for exp in experiments.values():
                print(f"{exp.name:32} {exp.hypothesis}")
            return 0

        if args.command == "summarize":
            text = render_summary(load_results(args.report_dir))
            if args.output:
                args.output.write_text(text, encoding="utf-8")
            print(text)
            return 0

        selected = _select(experiments, args.names, args.all)
        if not selected:
            print("Nothing to run: pass experiment names or --all", file=sys.stderr)
            return 2

        if args.dry_run:
            print("Plan (nothing will be touched):")
            for exp in selected:
                print(_plan(exp, args.duration_scale))
            return 0

        runner = ChaosRunner(
            prom=PromClient(args.prom_url), kube=Kube(), slos=slos, root=root
        )
        results = [runner.run(exp, scale=args.duration_scale) for exp in selected]
        write_reports(results, args.report_dir)
        print(render_summary(results))
        healthy = all(result.verdict == "passed" for result in results)
        return 1 if (args.fail_on_breach and not healthy) else 0

    except (SpecError, PromError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
