import pytest

from chaosctl.models import ChaosAction, SloGate

from .conftest import FakeKube, World, make_experiment, make_runner


def run(world, kube=None, **experiment_overrides):
    kube = kube or FakeKube(world)
    return make_runner(world, kube).run(make_experiment(**experiment_overrides)), kube


def test_hypothesis_confirmed_when_slos_hold_during_and_after_chaos():
    world = World(chaos={"good": 997, "total": 1000, "p95": 0.45})
    result, _ = run(world)
    assert result.verdict == "passed"
    assert result.reasons == []
    availability = next(s for s in result.slos if s.name == "availability")
    assert availability.burn_rate == pytest.approx(0.6)
    assert availability.passed is True


def test_hypothesis_rejected_when_availability_drops_below_objective():
    world = World(chaos={"good": 950, "total": 1000, "p95": 0.3})
    result, _ = run(world)
    assert result.verdict == "failed"
    assert any("availability" in reason and "during chaos" in reason for reason in result.reasons)
    availability = next(s for s in result.slos if s.name == "availability")
    assert availability.burn_rate > 1


def test_failure_to_recover_is_a_failure_even_if_chaos_was_fine():
    world = World(recovered={"good": 900, "total": 1000, "p95": 0.2})
    result, _ = run(world)
    assert result.verdict == "failed"
    assert any("did not recover" in reason for reason in result.reasons)


def test_unhealthy_steady_state_means_no_fault_is_injected():
    world = World(steady={"good": 900, "total": 1000, "p95": 0.2})
    result, kube = run(world)
    assert result.verdict == "inconclusive"
    assert "apply" not in world.calls
    assert any("already violated" in reason for reason in result.reasons)


def test_no_data_in_steady_state_is_inconclusive_not_passed():
    world = World(steady={"good": 0, "total": 0, "p95": None})
    result, _ = run(world)
    assert result.verdict == "inconclusive"
    assert "apply" not in world.calls
    assert any("no data" in reason for reason in result.reasons)


def test_guard_rail_refuses_unlabelled_namespaces():
    world = World()
    result, _ = run(world, kube=FakeKube(world, allowed=False))
    assert result.verdict == "inconclusive"
    assert world.calls == ["guard:chaos-lab"]
    assert "chaos-lab/allowed=true" in result.reasons[0]


def test_blast_radius_abort_removes_the_fault_early():
    world = World(chaos={"good": 300, "total": 1000, "p95": 2.0})  # 70% errors > 50% ceiling
    started = world.now
    result, _ = run(world)
    assert result.verdict == "aborted"
    assert "delete" in world.calls
    assert any("abort threshold" in reason for reason in result.reasons)
    # steady 60s + one 10s poll + recovery 60s, well under the full 120s of chaos
    assert world.now - started < 60 + 120 + 60


def test_fault_is_removed_even_when_injection_blows_up():
    world = World()
    kube = FakeKube(world, fail_inject=True)
    try:
        make_runner(world, kube).run(make_experiment())
    except Exception:  # noqa: BLE001 - the point is that cleanup still ran
        pass
    assert "delete" in world.calls


def test_failed_recovery_is_loud():
    world = World()
    result, _ = run(world, kube=FakeKube(world, fail_recover=True))
    assert result.verdict == "failed"
    assert any("RECOVERY FAILED" in reason for reason in result.reasons)


def test_informational_slo_is_reported_but_does_not_decide_the_verdict():
    world = World(chaos={"good": 999, "total": 1000, "p95": 3.0})  # p95 far above 0.8s
    result, _ = run(
        world, slos=(SloGate("availability"), SloGate("latency-p95", gate=False))
    )
    assert result.verdict == "passed"
    latency = next(s for s in result.slos if s.name == "latency-p95")
    assert latency.chaos.passed is False and latency.passed is None


def test_per_experiment_objective_override():
    world = World(chaos={"good": 985, "total": 1000, "p95": 0.2})  # 98.5%
    strict, _ = run(world)
    assert strict.verdict == "failed"

    relaxed_world = World(chaos={"good": 985, "total": 1000, "p95": 0.2})
    relaxed, _ = run(
        relaxed_world, slos=(SloGate("availability", objective=98.0), SloGate("latency-p95"))
    )
    assert relaxed.verdict == "passed"


def test_script_experiments_use_inject_and_recover_commands():
    world = World()
    action = ChaosAction(
        type="script", inject=("bash", "node.sh", "inject"), recover=("bash", "node.sh", "recover")
    )
    result, _ = run(world, chaos=action)
    assert result.verdict == "passed"
    assert world.calls[1:3] == ["exec:bash node.sh inject", "exec:bash node.sh recover"]


def test_duration_scale_shrinks_phases_but_not_below_the_floor():
    world = World()
    result, _ = run(world)
    assert result.phases == {"steady": 60, "chaos": 120, "recovery": 60}

    fast_world = World()
    fast = make_runner(fast_world, FakeKube(fast_world)).run(make_experiment(), scale=0.01)
    assert fast.phases == {"steady": 10, "chaos": 10, "recovery": 10}
