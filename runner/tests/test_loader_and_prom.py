import json
from pathlib import Path

import httpx
import pytest

from chaosctl.loader import SpecError, load_experiment, load_slos, validate
from chaosctl.prom import PromClient, PromError

SLO_YAML = """
slos:
  - name: availability
    kind: ratio
    objective: 99.5
    good: 'g(__WINDOW__)'
    total: 't(__WINDOW__)'
  - name: latency-p95
    kind: quantile
    objective: 0.8
    query: 'q(__WINDOW__)'
"""

EXPERIMENT_YAML = """
name: demo
hypothesis: it survives
chaos: {type: manifest, file: chaos/manifests/demo.yaml, kind: PodChaos, name: demo}
phases: {steady_seconds: 60, chaos_seconds: 120, recovery_seconds: 60}
slos:
  - {name: availability}
  - {name: latency-p95, gate: false, objective: 1.5}
"""

MANIFEST = """
apiVersion: chaos-mesh.org/v1alpha1
kind: PodChaos
metadata: {name: demo, namespace: chaos-lab}
spec: {}
"""


def make_repo(tmp_path: Path, experiment=EXPERIMENT_YAML, manifest=MANIFEST) -> Path:
    (tmp_path / "slo").mkdir()
    (tmp_path / "slo" / "slos.yaml").write_text(SLO_YAML)
    (tmp_path / "experiments").mkdir()
    (tmp_path / "experiments" / "demo.yaml").write_text(experiment)
    (tmp_path / "chaos" / "manifests").mkdir(parents=True)
    if manifest is not None:
        (tmp_path / "chaos" / "manifests" / "demo.yaml").write_text(manifest)
    return tmp_path


def test_slos_and_experiment_load(tmp_path):
    root = make_repo(tmp_path)
    slos = load_slos(root / "slo" / "slos.yaml")
    assert slos["availability"].kind == "ratio"
    experiment = load_experiment(root / "experiments" / "demo.yaml")
    assert experiment.phases.chaos == 120
    assert experiment.slos[1].gate is False and experiment.slos[1].objective == 1.5


def test_consistent_repo_validates(tmp_path):
    assert validate(make_repo(tmp_path)) == []


def test_unknown_slo_is_reported(tmp_path):
    root = make_repo(tmp_path, EXPERIMENT_YAML.replace("name: availability", "name: nope"))
    assert any("unknown SLO 'nope'" in problem for problem in validate(root))


def test_missing_manifest_is_reported(tmp_path):
    assert any("does not exist" in p for p in validate(make_repo(tmp_path, manifest=None)))


def test_manifest_kind_or_name_mismatch_is_reported(tmp_path):
    root = make_repo(tmp_path, manifest=MANIFEST.replace("name: demo,", "name: other,"))
    assert any("does not define PodChaos/demo" in p for p in validate(root))


def test_namespace_mismatch_is_reported(tmp_path):
    root = make_repo(tmp_path, manifest=MANIFEST.replace("chaos-lab", "production"))
    assert any("namespace 'production'" in p for p in validate(root))


def test_experiment_with_only_informational_slos_is_rejected(tmp_path):
    spec = EXPERIMENT_YAML.replace("- {name: availability}", "- {name: availability, gate: false}")
    assert any("gating SLO" in p for p in validate(make_repo(tmp_path, spec)))


def test_bad_slo_definition_raises(tmp_path):
    path = tmp_path / "slos.yaml"
    path.write_text("slos:\n  - {name: x, kind: ratio, objective: 99}\n")
    with pytest.raises(SpecError):
        load_slos(path)


def _prom(handler) -> PromClient:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return PromClient("http://prom:9090", client=client)


def test_prom_returns_the_first_sample():
    def handler(request):
        assert request.url.params["query"] == "up"
        body = {"status": "success", "data": {"result": [{"value": [1, "0.5"]}]}}
        return httpx.Response(200, content=json.dumps(body))

    assert _prom(handler).query("up", at=1700000000) == 0.5


def test_prom_empty_and_nan_mean_no_data():
    empty = {"status": "success", "data": {"result": []}}
    nan = {"status": "success", "data": {"result": [{"value": [1, "NaN"]}]}}
    assert _prom(lambda r: httpx.Response(200, json=empty)).query("x") is None
    assert _prom(lambda r: httpx.Response(200, json=nan)).query("x") is None


def test_prom_errors_are_raised_not_swallowed():
    with pytest.raises(PromError):
        _prom(lambda r: httpx.Response(500)).query("x")
    with pytest.raises(PromError):
        _prom(lambda r: httpx.Response(200, json={"status": "error", "error": "bad"})).query("x")
