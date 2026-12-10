"""Rescore through SLURM (Phase 10): rescore_execution or execution, leftover jobs, robust submit and lag."""

from pathlib import Path

import pytest
import yaml

from fake_slurm import FakeSlurm
from june_fit import fit_spec, trial_frame
from june_fit.backends import SlurmBackend
from june_fit.cli import main
from june_fit.evaluator import Evaluator
from june_fit.trial_store import TrialStore
from test_rescore import NEW_EVALUATOR_SCRIPT, best_json
from test_slurm_backend import BAD_PARTITION, TRANSIENT, write_slurm_fit

FIT_FLAGS = ["-q", "debug", "-t", "00:10:00", "-n", "1"]
RESCORE_EXECUTION = {
    "backend": "slurm", "max_concurrent": 2, "poll_interval": 0.02,
    "slurm": {"time": "00:20:00", "cpus_per_task": 1},
}
RESCORE_FLAGS = ["-t", "00:20:00", "-c", "1"]


def finished_slurm_fit(root: Path, rescore_execution: dict | None = None) -> Path:
    """A 3-Trial fit run on the installed fake SLURM, then a changed evaluator (and rescore_execution if given)."""
    fit_path = write_slurm_fit(root, n_trials=3)
    assert main(["fit", str(fit_path)]) == 0
    (root / "evaluate.py").write_text(NEW_EVALUATOR_SCRIPT)
    if rescore_execution is not None:
        fit = yaml.safe_load(fit_path.read_text())
        fit["rescore_execution"] = rescore_execution
        fit_path.write_text(yaml.safe_dump(fit, sort_keys=False))
    return fit_path


def flags(sbatch_argv: list[str]) -> list[str]:
    """The resource flags of an sbatch call: what lies between -J <name> and the script."""
    return sbatch_argv[sbatch_argv.index("-J") + 2 : -1]


def sbatch_names(fake: FakeSlurm) -> list[str]:
    return [argv[argv.index("-J") + 1] for argv in fake.calls("sbatch")]


def test_rescore_submits_with_rescore_execution_flags_while_the_fit_used_execution(tmp_path, monkeypatch, capsys):
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch)
    fit_path = finished_slurm_fit(tmp_path / "fit", RESCORE_EXECUTION)
    capsys.readouterr()
    assert main(["rescore", str(fit_path)]) == 0
    out = capsys.readouterr().out
    assert "rescore sbatch flags: -t 00:20:00 -c 1" in out and "rescored 3 Trial(s)" in out
    calls = fake.calls("sbatch")
    assert [flags(argv) for argv in calls] == [FIT_FLAGS] * 3 + [RESCORE_FLAGS] * 3
    assert all("-rescore-" in name for name in sbatch_names(fake)[3:])
    assert best_json(capsys, fit_path)["unscored"] == []


def test_without_rescore_execution_rescore_uses_execution_in_full(tmp_path, monkeypatch, capsys):
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch)
    fit_path = finished_slurm_fit(tmp_path / "fit")
    capsys.readouterr()
    assert main(["rescore", str(fit_path)]) == 0
    assert "rescore sbatch flags: -q debug -t 00:10:00 -n 1" in capsys.readouterr().out
    assert [flags(argv) for argv in fake.calls("sbatch")] == [FIT_FLAGS] * 6


def test_local_rescore_execution_runs_rescores_locally_after_a_slurm_fit(tmp_path, monkeypatch, capsys):
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch)
    fit_path = finished_slurm_fit(tmp_path / "fit", {"backend": "local", "poll_interval": 0.02})
    assert main(["rescore", str(fit_path)]) == 0
    assert len(fake.calls("sbatch")) == 3, "only the fit's"
    assert best_json(capsys, fit_path)["unscored"] == []


def test_leftover_rescore_job_is_found_by_its_token_scoped_name_and_cancelled(tmp_path, monkeypatch, capsys):
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch)
    fit_path = finished_slurm_fit(tmp_path / "fit", RESCORE_EXECUTION)
    spec = fit_spec.load(fit_path)
    evaluator = Evaluator.of(spec)
    with TrialStore(spec.paths.trial_root) as store:
        first_trial = store.trials()[0]
        token = store.fit_token()
    rescore_dir = trial_frame.prepare_rescore(spec, first_trial, evaluator)
    rescore_dir.job_script.write_text("sleep 600\n")
    job_name = trial_frame.rescore_job_name(spec, token.token, first_trial.trial_number, evaluator.id)
    leftover = SlurmBackend(spec.paths.trial_root, spec.rescore_with().slurm, token.created_at)
    job_id = leftover.submit(rescore_dir.job_files(), job_name)
    capsys.readouterr()

    assert main(["rescore", str(fit_path)]) == 0
    out = capsys.readouterr().out
    assert f"trial 1: discarding rescore job {job_id} left by an earlier rescore; running again" in out
    assert fake.calls("scancel") == [[job_id]]
    assert any(f"--name={job_name}" in argv for argv in fake.calls("sacct"))
    assert fake.state()["jobs"][job_id]["state"].startswith("CANCELLED")
    assert best_json(capsys, fit_path)["unscored"] == []


def test_transient_sbatch_errors_during_rescore_are_retried(tmp_path, monkeypatch, capsys):
    # The fit makes sbatch calls 1-3; the rescore's first two calls fail transiently.
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, sbatch_errors={4: TRANSIENT, 5: TRANSIENT})
    monkeypatch.setattr(SlurmBackend, "submit_delays", (0.0, 0.0, 0.0, 0.0))
    fit_path = finished_slurm_fit(tmp_path / "fit", RESCORE_EXECUTION)
    assert main(["rescore", str(fit_path)]) == 0
    assert len(fake.calls("sbatch")) == 3 + 2 + 3
    assert len(fake.state()["jobs"]) == 6, "no duplicate rescore job"
    assert best_json(capsys, fit_path)["unscored"] == []


def test_refused_rescore_submit_drains_exits_1_and_the_next_rescore_scores_the_rest(tmp_path, monkeypatch, capsys):
    # Rescore submits two jobs at once (sbatch calls 4 and 5); call 5 is refused.
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, sbatch_errors={5: BAD_PARTITION})
    fit_path = finished_slurm_fit(tmp_path / "fit", RESCORE_EXECUTION)
    capsys.readouterr()
    assert main(["rescore", str(fit_path)]) == 1
    captured = capsys.readouterr()
    assert BAD_PARTITION in captured.err and "rescore again" in captured.err
    assert "rescored 1 Trial(s)" in captured.out, "the job already running was drained"
    assert len(fake.calls("sbatch")) == 5, "no submit after the refusal"
    assert best_json(capsys, fit_path)["unscored"] == [2, 3]

    assert main(["rescore", str(fit_path)]) == 0
    assert best_json(capsys, fit_path)["unscored"] == []


def test_rescore_under_sacct_lag_records_no_failures(tmp_path, monkeypatch, capsys):
    FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, sacct_lag=3)
    fit_path = finished_slurm_fit(tmp_path / "fit", RESCORE_EXECUTION)
    capsys.readouterr()
    assert main(["rescore", str(fit_path)]) == 0
    assert "not scored" not in capsys.readouterr().err
    assert best_json(capsys, fit_path)["unscored"] == []


def test_rescore_whose_sacct_keeps_failing_exits_1_and_the_next_rescore_scores_every_trial(
    tmp_path, monkeypatch, capsys
):
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch)
    fit_path = finished_slurm_fit(tmp_path / "fit", RESCORE_EXECUTION)
    monkeypatch.setattr(SlurmBackend, "outage_warn_after", 0.3)
    monkeypatch.setattr(SlurmBackend, "outage_give_up_after", 1.0)
    fake.update(down={"sacct": None})
    capsys.readouterr()
    assert main(["rescore", str(fit_path)]) == 1
    err = capsys.readouterr().err
    assert "Problem talking to the database" in err and "rescore again" in err

    fake.update()
    assert main(["rescore", str(fit_path)]) == 0
    assert best_json(capsys, fit_path)["unscored"] == []
