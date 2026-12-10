"""result.json parsing, how a finished job maps to complete or a failure class, and the evaluate step job.sh runs."""

import json
from types import SimpleNamespace

import pytest

from conftest import FitDir
from june_fit import fit_spec, trial_frame
from june_fit.backends import JobState, JobStatus
from june_fit.evaluator import Evaluator
from june_fit.renderer import RenderTarget
from june_fit.trial_dir import TrialDir
from june_fit.trial_frame import ResultError, collect, read_result


def write_result(tmp_path, text):
    TrialDir(tmp_path).result.write_text(text)
    return TrialDir(tmp_path).result


def test_valid_result_is_read(tmp_path):
    path = write_result(tmp_path, json.dumps({"loss": 1.5, "status": "ok", "terms": {"deaths": 1.0}}))
    result = read_result(path)
    assert result.loss == 1.5 and result.terms == {"deaths": 1.0}


def test_missing_result_is_an_error(tmp_path):
    with pytest.raises(ResultError, match="no result.json"):
        read_result(TrialDir(tmp_path).result)


@pytest.mark.parametrize(
    "text, message",
    [
        ('{"loss": 1.0, "status": "error"}', "status 'error'"),
        ('{"loss": 1.0}', "status None"),
        ('{"loss": NaN, "status": "ok"}', "not finite"),
        ('{"loss": Infinity, "status": "ok"}', "not finite"),
        ('{"loss": -Infinity, "status": "ok"}', "not finite"),
        ('{"loss": "1.0", "status": "ok"}', "must be a number"),
        ('{"loss": true, "status": "ok"}', "must be a number"),
        ("[1.0]", "JSON object"),
        ("{not json", "unreadable"),
    ],
)
def test_bad_result_is_an_error(tmp_path, text, message):
    with pytest.raises(ResultError, match=message):
        read_result(write_result(tmp_path, text))


def test_succeeded_job_with_good_result_is_complete(tmp_path):
    write_result(tmp_path, '{"loss": 0.25, "status": "ok"}')
    outcome = collect(TrialDir(tmp_path), JobStatus(JobState.SUCCEEDED))
    assert outcome.result.loss == 0.25 and outcome.failure_class is None


def test_succeeded_job_without_result_is_model_failure(tmp_path):
    outcome = collect(TrialDir(tmp_path), JobStatus(JobState.SUCCEEDED))
    assert outcome.failure_class == "model" and "no result.json" in outcome.failure_reason


def test_failed_job_is_model_failure(tmp_path):
    outcome = collect(TrialDir(tmp_path), JobStatus(JobState.FAILED, "run command exited 3"))
    assert outcome.failure_class == "model" and outcome.failure_reason == "run command exited 3"


def test_job_over_a_resource_limit_is_resource_limit_failure(tmp_path):
    outcome = collect(TrialDir(tmp_path), JobStatus(JobState.RESOURCE_LIMIT, "wall time reached"))
    assert outcome.failure_class == "resource_limit" and "wall time reached" in outcome.failure_reason


@pytest.mark.parametrize("state", [JobState.INFRA_FAILED, JobState.CANCELLED])
def test_infrastructure_states_are_infrastructure_failures(tmp_path, state):
    write_result(tmp_path, '{"loss": 0.25, "status": "ok"}')
    outcome = collect(TrialDir(tmp_path), JobStatus(state, "node lost"))
    assert outcome.failure_class == "infrastructure" and state.value in outcome.failure_reason
    assert outcome.result is None


def test_job_the_backend_forgot_is_complete_if_its_result_is_valid(tmp_path):
    write_result(tmp_path, '{"loss": 0.25, "status": "ok"}')
    assert collect(TrialDir(tmp_path), JobStatus(JobState.UNKNOWN, "no record")).result.loss == 0.25


@pytest.mark.parametrize("result_text", [None, '{"loss": null, "status": "ok"}'])
def test_job_the_backend_forgot_without_valid_result_is_infrastructure_failure(tmp_path, result_text):
    if result_text is not None:
        write_result(tmp_path, result_text)
    outcome = collect(TrialDir(tmp_path), JobStatus(JobState.UNKNOWN, "no record"))
    assert outcome.failure_class == "infrastructure" and "unknown" in outcome.failure_reason


def test_failed_job_with_result_is_still_model_failure(tmp_path):
    write_result(tmp_path, '{"loss": 0.25, "status": "ok"}')
    assert collect(TrialDir(tmp_path), JobStatus(JobState.FAILED, "evaluate command exited 1")).failure_class == "model"


def evaluate_line(job_script_text):
    """The command job.sh runs in its last subshell: the evaluate step."""
    lines = job_script_text.splitlines()
    return lines[len(lines) - 1 - lines[::-1].index("(") + 1]


@pytest.fixture
def quoting_spec(tmp_path):
    """A fit whose run_var and Trial dirs (so trial_dir and result_path) need shell quoting."""
    fit = FitDir(tmp_path / "it's fit")
    fit.edit_fit(lambda fit_yaml: fit_yaml.update(
        run_vars={**fit_yaml["run_vars"], "data_dir": "observed data"},
        evaluate="python evaluate.py --data {data_dir} --run-dir {trial_dir} --out {result_path}",
    ))
    return fit_spec.load(fit.fit_path)


def test_job_script_runs_the_evaluators_own_command(quoting_spec):
    evaluator = Evaluator.of(quoting_spec)
    prepared = trial_frame.prepare(quoting_spec, 1, quoting_spec.initial_values(), quoting_spec.seed, evaluator, "jf-job")
    builtins = RenderTarget.trial(quoting_spec, prepared.trial_dir, quoting_spec.seed).builtins
    assert evaluate_line(prepared.trial_dir.job_script.read_text()) == evaluator.command(builtins)
    assert "'observed data'" in evaluator.command(builtins)


def test_prepare_renders_and_records_the_trials_own_seed(quoting_spec):
    prepared = trial_frame.prepare(quoting_spec, 1, quoting_spec.initial_values(), 99, Evaluator.of(quoting_spec), "jf-job")
    assert json.loads(prepared.trial_dir.manifest.read_text())["seed"] == 99
    assert RenderTarget.trial(quoting_spec, prepared.trial_dir, 99).builtins["seed"] == 99


def test_rescore_job_script_runs_the_evaluators_own_command(quoting_spec):
    evaluator = Evaluator.of(quoting_spec)
    trial_frame.prepare(quoting_spec, 1, quoting_spec.initial_values(), quoting_spec.seed, evaluator, "jf-job")
    trial = SimpleNamespace(trial_number=1, seed=7)
    rescore_dir = trial_frame.prepare_rescore(quoting_spec, trial, evaluator)
    trial_builtins = RenderTarget.trial(quoting_spec, TrialDir.of(quoting_spec, 1), 7).builtins
    builtins = {**trial_builtins, "result_path": str(rescore_dir.result)}
    assert evaluate_line(rescore_dir.job_script.read_text()) == evaluator.command(builtins)


DISK_FULL_MESSAGES = ["No space left on device", "Disk quota exceeded"]


@pytest.mark.parametrize("message", DISK_FULL_MESSAGES)
@pytest.mark.parametrize("log", ["stdout", "stderr"])
@pytest.mark.parametrize(
    "status",
    [
        JobStatus(JobState.FAILED, "run command exited 1"),
        JobStatus(JobState.SUCCEEDED),  # exited 0 but wrote no result
        JobStatus(JobState.RESOURCE_LIMIT, "wall time reached"),
        JobStatus(JobState.UNKNOWN, "no record"),
    ],
)
def test_failed_job_that_logged_disk_full_is_infrastructure_failure_whatever_its_exit(tmp_path, message, log, status):
    job_dir = TrialDir(tmp_path)
    getattr(job_dir, log).write_text(f"writing output\nOSError: [Errno 28] {message}: 'out.h5'\n")
    outcome = collect(job_dir, status)
    assert (outcome.failure_class, outcome.failure_reason) == ("infrastructure", trial_frame.DISK_FULL)


def test_disk_full_is_found_near_the_end_of_a_large_log(tmp_path):
    job_dir = TrialDir(tmp_path)
    job_dir.stderr.write_text("x" * 5_000_000 + "\nNo space left on device\n" + "y" * 60_000)
    assert collect(job_dir, JobStatus(JobState.FAILED, "run command exited 1")).failure_reason == trial_frame.DISK_FULL


def test_only_the_last_64_kib_of_a_log_is_scanned(tmp_path):
    job_dir = TrialDir(tmp_path)
    job_dir.stderr.write_text("No space left on device\n" + "y" * 70_000)
    assert collect(job_dir, JobStatus(JobState.FAILED, "run command exited 1")).failure_class == "model"


def test_complete_job_that_logged_disk_full_is_still_complete(tmp_path):
    write_result(tmp_path, '{"loss": 0.25, "status": "ok"}')
    TrialDir(tmp_path).stderr.write_text("No space left on device\n")
    assert collect(TrialDir(tmp_path), JobStatus(JobState.SUCCEEDED)).result.loss == 0.25
