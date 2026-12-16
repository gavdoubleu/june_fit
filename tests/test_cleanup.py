"""The optional Cleanup step (ADR-0003): run after a successful evaluate, never in a Rescore, never failing a Trial."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from conftest import FitDir
from june_fit import fit_spec, trial_frame
from june_fit.cli import main
from june_fit.evaluator import Evaluator
from june_fit.fit_spec import FitSpecError
from june_fit.trial_dir import TrialDir
from june_fit.trial_store import TrialStore
from test_fit_failures import write_crashing_fit

# Deletes the model output; exits 1 (keeping it) for the trial ids listed in cleanup_fails.txt.
CLEANUP_SCRIPT = """\
import os, sys
open(sys.argv[1] + "/cleanup_ran", "w").close()
if sys.argv[2] in open("cleanup_fails.txt").read().split():
    sys.exit("cleanup broke")
os.remove(sys.argv[1] + "/output.json")
"""


def write_cleanup_fit(root: Path, cleanup_fails: list[str], crash_trials: list[str] = (), n_trials: int = 3) -> Path:
    fit_path = write_crashing_fit(
        root, list(crash_trials), n_trials, cleanup="{python} cleanup.py {trial_dir} {trial_id}"
    )
    (root / "cleanup.py").write_text(CLEANUP_SCRIPT)
    (root / "cleanup_fails.txt").write_text("\n".join(cleanup_fails) + "\n")
    return fit_path


def exit_codes(trial_dir: Path) -> dict:
    return json.loads((trial_dir / "exit_codes.json").read_text())


# fit.yaml


def test_cleanup_is_optional(fit_dir):
    assert fit_spec.load(fit_dir.fit_path).cleanup is None


def test_cleanup_is_loaded_and_checked_like_run(fit_dir):
    fit_dir.edit_fit(lambda fit: fit.update(cleanup="python cleanup.py {trial_dir} {world}"))
    assert fit_spec.load(fit_dir.fit_path).cleanup == "python cleanup.py {trial_dir} {world}"
    fit_dir.edit_fit(lambda fit: fit.update(cleanup="python cleanup.py {nowhere}"))
    with pytest.raises(FitSpecError, match=r"cleanup: unknown placeholder\(s\) \['nowhere'\]"):
        fit_spec.load(fit_dir.fit_path)
    fit_dir.edit_fit(lambda fit: fit.update(cleanup=""))
    with pytest.raises(FitSpecError, match="cleanup: must be a non-empty command string"):
        fit_spec.load(fit_dir.fit_path)


def test_cleanup_is_not_in_the_spec_hash(fit_dir):
    without = fit_spec.load(fit_dir.fit_path).spec_hash()
    fit_dir.edit_fit(lambda fit: fit.update(cleanup="python cleanup.py {trial_dir}"))
    assert fit_spec.load(fit_dir.fit_path).spec_hash() == without


def test_a_run_var_used_only_by_cleanup_counts_as_used(fit_dir):
    fit_dir.edit_fit(lambda fit: fit.update(
        run_vars={**fit["run_vars"], "keep": "summary"}, cleanup="python cleanup.py {keep}"
    ))
    assert "keep" in fit_spec.load(fit_dir.fit_path).command_placeholders()


# job.sh


def test_job_script_without_cleanup_has_no_cleanup_step(tmp_path):
    spec = fit_spec.load(FitDir(tmp_path / "fit").fit_path)
    prepared = trial_frame.prepare(spec, 1, spec.initial_values(), spec.seed, Evaluator.of(spec), "jf-job")
    assert "cleanup" not in prepared.trial_dir.job_script.read_text()
    assert not (prepared.trial_dir.path / "cleanup_command").exists()


def test_prepare_records_the_filled_cleanup_command(tmp_path):
    fit = FitDir(tmp_path / "fit")
    fit.edit_fit(lambda fit_yaml: fit_yaml.update(cleanup="python cleanup.py {trial_dir} {world}"))
    spec = fit_spec.load(fit.fit_path)
    prepared = trial_frame.prepare(spec, 1, spec.initial_values(), spec.seed, Evaluator.of(spec), "jf-job")
    expected = f"python cleanup.py {prepared.trial_dir.path} /nobackup/worlds/england.h5"
    assert prepared.trial_dir.cleanup_command.read_text() == expected
    assert expected in prepared.trial_dir.job_script.read_text()


def test_rescore_job_script_never_runs_cleanup(tmp_path):
    fit = FitDir(tmp_path / "fit")
    fit.edit_fit(lambda fit_yaml: fit_yaml.update(cleanup="python cleanup.py {trial_dir}"))
    spec = fit_spec.load(fit.fit_path)
    evaluator = Evaluator.of(spec)
    trial_frame.prepare(spec, 1, spec.initial_values(), spec.seed, evaluator, "jf-job")
    rescore_dir = trial_frame.prepare_rescore(spec, SimpleNamespace(trial_number=1, seed=7), evaluator)
    assert "cleanup" not in rescore_dir.job_script.read_text()


# exit_codes.json


@pytest.mark.parametrize(
    "text, expected",
    [
        ('{"run": 0, "evaluate": 0}', None),
        ('{"run": 0, "evaluate": 0, "cleanup": null}', None),
        ('{"run": 0, "evaluate": 0, "cleanup": 0}', 0),
        ('{"run": 0, "evaluate": 0, "cleanup": 3}', 3),
    ],
)
def test_cleanup_exit_is_read_and_older_files_without_it_still_read(tmp_path, text, expected):
    job_dir = TrialDir(tmp_path)
    job_dir.exit_codes.write_text(text)
    assert trial_frame.cleanup_exit(job_dir) == expected


def test_cleanup_exit_is_none_without_exit_codes(tmp_path):
    assert trial_frame.cleanup_exit(TrialDir(tmp_path)) is None


# The fit


def test_cleanup_runs_after_a_scored_trial_and_shrinks_its_output(tmp_path):
    fit_path = write_cleanup_fit(tmp_path, [])
    assert main(["fit", str(fit_path)]) == 0
    with TrialStore(tmp_path / "trials") as store:
        assert [trial.state for trial in store.trials()] == ["complete"] * 3
    for trial_dir in sorted((tmp_path / "trials").glob("trial-*")):
        assert not (trial_dir / "output.json").exists()
        assert (trial_dir / "result.json").exists() and (trial_dir / "manifest.json").exists()
        assert exit_codes(trial_dir) == {"run": 0, "evaluate": 0, "cleanup": 0}
        assert (trial_dir / "cleanup_command").read_text().endswith(f"cleanup.py {trial_dir} {trial_dir.name}")


def test_cleanup_does_not_run_when_the_run_fails(tmp_path):
    fit_path = write_cleanup_fit(tmp_path, [], crash_trials=["trial-0002"])
    assert main(["fit", str(fit_path)]) == 0
    crashed = tmp_path / "trials" / "trial-0002"
    assert not (crashed / "cleanup_ran").exists()
    assert exit_codes(crashed) == {"run": 1, "evaluate": None, "cleanup": None}


def test_cleanup_does_not_run_when_evaluate_fails(tmp_path):
    fit_path = write_cleanup_fit(tmp_path, [])
    fit = yaml.safe_load(fit_path.read_text())
    fit["evaluate"] = "{python} -c 'import sys; sys.exit(4)' {result_path}"
    fit_path.write_text(yaml.safe_dump(fit, sort_keys=False))
    assert main(["fit", str(fit_path)]) == 1  # the first Trial's Model failure stops the fit
    first = tmp_path / "trials" / "trial-0001"
    assert not (first / "cleanup_ran").exists()
    assert exit_codes(first) == {"run": 0, "evaluate": 4, "cleanup": None}


def test_failed_cleanup_after_the_first_trial_is_warned_about_and_counted(tmp_path, capsys):
    fit_path = write_cleanup_fit(tmp_path, ["trial-0002"])
    assert main(["fit", str(fit_path)]) == 0
    out = capsys.readouterr().out
    failed = tmp_path / "trials" / "trial-0002"
    assert "trial-0002: cleanup exited 1" in out and str(failed / "job.err") in out
    with TrialStore(tmp_path / "trials") as store:
        assert [trial.state for trial in store.trials()] == ["complete"] * 3
    assert (failed / "output.json").exists()
    assert exit_codes(failed) == {"run": 0, "evaluate": 0, "cleanup": 1}
    assert main(["status", str(fit_path)]) == 0
    assert "cleanup failed: 1 complete Trial(s): 2" in capsys.readouterr().out


def test_failed_cleanup_of_the_first_trial_stops_the_fit_as_a_broken_setup(tmp_path, capsys):
    fit_path = write_cleanup_fit(tmp_path, ["trial-0001"])
    assert main(["fit", str(fit_path)]) == 1
    error = capsys.readouterr().err
    assert "first Trial's cleanup exited 1" in error
    assert str(tmp_path / "trials" / "trial-0001" / "job.err") in error
    with TrialStore(tmp_path / "trials") as store:
        assert [trial.state for trial in store.trials()] == ["complete"]


def test_status_without_cleanup_says_nothing_about_it(tmp_path, capsys):
    fit_path = write_crashing_fit(tmp_path, [], n_trials=1)
    assert main(["fit", str(fit_path)]) == 0
    capsys.readouterr()
    assert main(["status", str(fit_path)]) == 0
    assert "cleanup" not in capsys.readouterr().out
