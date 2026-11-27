from chaosctl.cli import main
from chaosctl.report import load_results, render_markdown, render_summary, write_reports

from .conftest import FakeKube, World, make_experiment, make_runner
from .test_loader_and_prom import make_repo


def _results():
    good = World(chaos={"good": 998, "total": 1000, "p95": 0.4})
    bad = World(chaos={"good": 900, "total": 1000, "p95": 0.4})
    passed = make_runner(good, FakeKube(good)).run(make_experiment(name="holds"))
    failed = make_runner(bad, FakeKube(bad)).run(make_experiment(name="breaks"))
    return [passed, failed]


def test_markdown_report_has_verdict_table_and_findings():
    passed, failed = _results()
    text = render_markdown(failed)
    assert "FAILED" in text and "| availability |" in text and "Findings" in text
    assert "PASSED" in render_markdown(passed)
    assert "Burn rate" in text


def test_summary_counts_confirmed_hypotheses_and_lists_failures():
    text = render_summary(_results())
    assert "1 of 2 experiments confirmed their hypothesis" in text
    assert "What to look at" in text and "breaks" in text


def test_reports_roundtrip_through_json(tmp_path):
    results = _results()
    written = write_reports(results, tmp_path)
    assert (tmp_path / "summary.md").exists() and len(written) == 5
    loaded = load_results(tmp_path)
    assert [r.name for r in loaded] == ["breaks", "holds"]
    assert loaded[0].slos[0].chaos.value == results[1].slos[0].chaos.value


def test_cli_validate_list_and_dry_run(tmp_path, capsys):
    root = make_repo(tmp_path)
    assert main(["--root", str(root), "validate"]) == 0
    assert main(["--root", str(root), "list"]) == 0
    assert "demo" in capsys.readouterr().out
    assert main(["--root", str(root), "run", "demo", "--dry-run"]) == 0
    assert "nothing will be touched" in capsys.readouterr().out


def test_cli_rejects_unknown_experiments(tmp_path, capsys):
    root = make_repo(tmp_path)
    assert main(["--root", str(root), "run", "ghost", "--dry-run"]) == 2
    assert "unknown experiment" in capsys.readouterr().err


def test_cli_summarize_reads_reports(tmp_path, capsys):
    write_reports(_results(), tmp_path)
    repo = tmp_path / "repo"
    repo.mkdir()
    root = make_repo(repo)
    assert main(["--root", str(root), "summarize", "--report-dir", str(tmp_path)]) == 0
    assert "Chaos experiment summary" in capsys.readouterr().out
