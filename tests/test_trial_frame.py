"""result.json parsing and how a finished job maps to complete or a failure class."""

import json
from types import SimpleNamespace

import pytest

from june_fit.backends import JobState, JobStatus
from june_fit.trial_dir import TrialDir
from june_fit.trial_frame import ResultError, collect, evaluator_id, read_result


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


def test_timed_out_job_is_timeout_failure(tmp_path):
    outcome = collect(TrialDir(tmp_path), JobStatus(JobState.TIMEOUT, "wall time reached"))
    assert outcome.failure_class == "timeout" and "wall time reached" in outcome.failure_reason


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


def evaluator_spec(workdir, evaluate, run_vars=None):
    return SimpleNamespace(paths=SimpleNamespace(workdir=workdir), evaluate=evaluate, run_vars=run_vars or {})


@pytest.mark.parametrize(
    "evaluate",
    [
        "evaluate.py {trial_dir}",
        "python evaluate.py {trial_dir}",
        ".venv/bin/python evaluate.py {trial_dir}",
        "{interpreter} evaluate.py {trial_dir}",
        "uv run evaluate.py {trial_dir}",
        "uv run --project . python scripts/../evaluate.py --trial {trial_dir}",
    ],
)
def test_editing_the_evaluator_script_changes_evaluator_id(tmp_path, evaluate):
    workdir = tmp_path / "work"
    (workdir / ".venv/bin").mkdir(parents=True)
    (workdir / "scripts").mkdir()
    outside_python = tmp_path / "python"
    outside_python.write_bytes(b"\x7fELF interpreter")
    (workdir / ".venv/bin/python").symlink_to(outside_python)
    script = workdir / "evaluate.py"
    script.write_text("loss = 1\n")
    spec = evaluator_spec(workdir, evaluate)
    before = evaluator_id(spec)
    script.write_text("loss = 2\n")
    assert evaluator_id(spec) != before


def test_absolute_interpreter_does_not_hide_the_script(tmp_path):
    interpreter = tmp_path / "opt/venv/bin/python"
    interpreter.parent.mkdir(parents=True)
    interpreter.write_bytes(b"\x7fELF interpreter")
    workdir = tmp_path / "work"
    workdir.mkdir()
    script = workdir / "evaluate.py"
    script.write_text("loss = 1\n")
    spec = evaluator_spec(workdir, f"{interpreter} evaluate.py {{trial_dir}}")
    before = evaluator_id(spec)
    interpreter.write_bytes(b"\x7fELF other interpreter")
    assert evaluator_id(spec) == before, "files outside workdir are not hashed"
    script.write_text("loss = 2\n")
    assert evaluator_id(spec) != before


def test_logs_and_data_the_evaluator_names_do_not_change_evaluator_id(tmp_path):
    (tmp_path / "evaluate.py").write_text("loss = 1\n")
    log, data = tmp_path / "eval.log", tmp_path / "observed.parquet"
    log.write_text("trial 1\n")
    data.write_bytes(b"rows")
    spec = evaluator_spec(tmp_path, "python evaluate.py --data observed.parquet {trial_dir} >> eval.log")
    before = evaluator_id(spec)
    log.write_text("trial 1\ntrial 2\n")
    data.write_bytes(b"more rows")
    assert evaluator_id(spec) == before


def test_editing_a_symlinked_script_outside_workdir_changes_evaluator_id(tmp_path):
    shared_script = tmp_path / "shared/evaluate.py"
    shared_script.parent.mkdir()
    shared_script.write_text("loss = 1\n")
    workdir = tmp_path / "work"
    (workdir / ".venv/bin").mkdir(parents=True)
    (tmp_path / "python").write_bytes(b"\x7fELF interpreter")
    (workdir / ".venv/bin/python").symlink_to(tmp_path / "python")
    (workdir / "evaluate.py").symlink_to("../shared/evaluate.py")
    spec = evaluator_spec(workdir, ".venv/bin/python evaluate.py {trial_dir}")
    before = evaluator_id(spec)
    shared_script.write_text("loss = 2\n")
    assert evaluator_id(spec) != before


def test_changing_a_run_var_the_evaluate_command_uses_changes_evaluator_id(tmp_path):
    (tmp_path / "evaluate.py").write_text("loss = 1\n")
    evaluate = "python evaluate.py --data {data_dir} {trial_dir} {result_path}"
    first_data = evaluator_spec(tmp_path, evaluate, {"data_dir": "data_v1"})
    second_data = evaluator_spec(tmp_path, evaluate, {"data_dir": "data_v2"})
    assert evaluator_id(first_data) != evaluator_id(second_data)


def test_run_vars_the_evaluate_command_does_not_use_leave_evaluator_id_alone(tmp_path):
    (tmp_path / "evaluate.py").write_text("loss = 1\n")
    evaluate = "python evaluate.py {trial_dir} {result_path}"
    without_run_vars = evaluator_spec(tmp_path, evaluate)
    with_model_run_var = evaluator_spec(tmp_path, evaluate, {"world": "london"})
    assert evaluator_id(with_model_run_var) == evaluator_id(without_run_vars)


def test_script_named_through_a_run_var_is_hashed(tmp_path):
    script = tmp_path / "evaluate.py"
    script.write_text("loss = 1\n")
    spec = evaluator_spec(tmp_path, "python {evaluator} {trial_dir}", {"evaluator": "evaluate.py"})
    before = evaluator_id(spec)
    script.write_text("loss = 2\n")
    assert evaluator_id(spec) != before
