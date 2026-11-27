"""Load and validate SLO definitions and experiment specs."""

from __future__ import annotations

from pathlib import Path

import yaml

from .models import ChaosAction, Experiment, Phases, SloDef, SloGate


class SpecError(ValueError):
    pass


def load_slos(path: Path) -> dict[str, SloDef]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    slos: dict[str, SloDef] = {}
    for raw in data.get("slos", []):
        try:
            slo = SloDef(
                name=raw["name"],
                description=raw.get("description", ""),
                kind=raw["kind"],
                objective=float(raw["objective"]),
                good=raw.get("good"),
                total=raw.get("total"),
                query=raw.get("query"),
                period_days=int(raw.get("period_days", 30)),
            )
        except KeyError as exc:
            raise SpecError(f"{path}: SLO is missing required field {exc}") from exc
        if slo.kind == "ratio" and not (slo.good and slo.total):
            raise SpecError(f"{path}: ratio SLO '{slo.name}' needs 'good' and 'total'")
        if slo.kind == "quantile" and not slo.query:
            raise SpecError(f"{path}: quantile SLO '{slo.name}' needs 'query'")
        if slo.kind not in ("ratio", "quantile"):
            raise SpecError(f"{path}: SLO '{slo.name}' has unknown kind '{slo.kind}'")
        if slo.name in slos:
            raise SpecError(f"{path}: duplicate SLO name '{slo.name}'")
        slos[slo.name] = slo
    return slos


def load_experiment(path: Path) -> Experiment:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    try:
        chaos = raw["chaos"]
        phases = raw["phases"]
        action = ChaosAction(
            type=chaos["type"],
            file=chaos.get("file"),
            kind=chaos.get("kind"),
            name=chaos.get("name"),
            inject=tuple(chaos.get("inject", ())),
            recover=tuple(chaos.get("recover", ())),
        )
        return Experiment(
            name=raw["name"],
            description=raw.get("description", ""),
            hypothesis=raw["hypothesis"],
            chaos=action,
            phases=Phases(
                steady=int(phases["steady_seconds"]),
                chaos=int(phases["chaos_seconds"]),
                recovery=int(phases["recovery_seconds"]),
            ),
            slos=tuple(
                SloGate(
                    name=item["name"],
                    gate=bool(item.get("gate", True)),
                    objective=float(item["objective"]) if "objective" in item else None,
                )
                for item in raw["slos"]
            ),
            namespace=raw.get("namespace", "chaos-lab"),
            abort_error_ratio=float(raw.get("abort", {}).get("error_ratio_above", 0.5)),
            tags=tuple(raw.get("tags", ())),
        )
    except KeyError as exc:
        raise SpecError(f"{path}: missing required field {exc}") from exc


def load_experiments(directory: Path) -> dict[str, Experiment]:
    experiments: dict[str, Experiment] = {}
    for path in sorted(directory.glob("*.yaml")):
        experiment = load_experiment(path)
        if experiment.name in experiments:
            raise SpecError(f"duplicate experiment name '{experiment.name}' ({path})")
        experiments[experiment.name] = experiment
    return experiments


def validate(root: Path) -> list[str]:
    """Cross-check specs, SLOs and Chaos Mesh manifests. Returns a list of problems."""
    problems: list[str] = []
    try:
        slos = load_slos(root / "slo" / "slos.yaml")
        experiments = load_experiments(root / "experiments")
    except (SpecError, OSError, yaml.YAMLError) as exc:
        return [str(exc)]

    if not experiments:
        problems.append("no experiments found in experiments/")

    for exp in experiments.values():
        where = f"experiment '{exp.name}'"
        if not any(gate.gate for gate in exp.slos):
            problems.append(f"{where}: needs at least one gating SLO")
        for gate in exp.slos:
            if gate.name not in slos:
                problems.append(f"{where}: unknown SLO '{gate.name}'")
        if min(exp.phases.steady, exp.phases.chaos, exp.phases.recovery) < 30:
            problems.append(f"{where}: every phase must last at least 30s")

        action = exp.chaos
        if action.type == "manifest":
            manifest = root / (action.file or "")
            if not action.file or not manifest.is_file():
                problems.append(f"{where}: manifest '{action.file}' does not exist")
                continue
            docs = [d for d in yaml.safe_load_all(manifest.read_text(encoding="utf-8")) if d]
            found = {(d.get("kind"), d.get("metadata", {}).get("name")) for d in docs}
            if (action.kind, action.name) not in found:
                problems.append(
                    f"{where}: manifest does not define {action.kind}/{action.name} (found {found})"
                )
            for doc in docs:
                namespace = doc.get("metadata", {}).get("namespace")
                if namespace != exp.namespace:
                    problems.append(
                        f"{where}: manifest namespace '{namespace}' != experiment '{exp.namespace}'"
                    )
        elif action.type == "script":
            if not action.inject or not action.recover:
                problems.append(f"{where}: a script experiment needs both inject and recover")
        else:
            problems.append(f"{where}: unknown chaos type '{action.type}'")
    return problems
