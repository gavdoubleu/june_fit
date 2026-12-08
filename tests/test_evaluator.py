"""Evaluator id stability: stored scores are keyed by it, so an unchanged spec must keep its id.

The golden values were computed by the id recipe as it stood when rescore landed (sha256 of the
evaluate command with run_vars filled and built-ins kept as {name}, then NUL and the script's
bytes, first 16 hex). If one of these fails, existing Trial databases would lose their scores.
"""

from types import SimpleNamespace

import pytest

from june_fit.evaluator import Evaluator

SCRIPT_TEXT = "loss = 1\n"


def evaluator_spec(workdir, evaluate, run_vars=None):
    return SimpleNamespace(paths=SimpleNamespace(workdir=workdir), evaluate=evaluate, run_vars=run_vars or {})


@pytest.fixture
def workdir(tmp_path):
    """A workdir with evaluate.py and a .venv python linking to a native binary outside it."""
    workdir = tmp_path / "work"
    (workdir / ".venv/bin").mkdir(parents=True)
    outside_python = tmp_path / "python"
    outside_python.write_bytes(b"\x7fELF interpreter")
    (workdir / ".venv/bin/python").symlink_to(outside_python)
    (workdir / "evaluate.py").write_text(SCRIPT_TEXT)
    return workdir


@pytest.mark.parametrize(
    ("evaluate", "run_vars", "golden_id"),
    [
        pytest.param(
            "python evaluate.py --trial {trial_dir} --out {result_path}", None, "0088e77300bbbf05", id="script-in-workdir"
        ),
        pytest.param(
            "python evaluate.py --data {data_dir} --out {result_path}",
            {"data_dir": "observed data"},
            "c724b40ff1cb1a8a",
            id="run-var-needing-quotes",
        ),
        pytest.param(
            ".venv/bin/python evaluate.py --out {result_path}", None, "d325ccf1f75f9e49", id="interpreter-passed-over"
        ),
        pytest.param(
            "/usr/bin/env python -m scorer --out {result_path}", None, "6a8bb50488018db9", id="no-script-found"
        ),
    ],
)
def test_unchanged_spec_keeps_its_evaluator_id(workdir, evaluate, run_vars, golden_id):
    assert Evaluator.of(evaluator_spec(workdir, evaluate, run_vars)).id == golden_id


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
    before = Evaluator.of(spec).id
    script.write_text("loss = 2\n")
    assert Evaluator.of(spec).id != before


def test_absolute_interpreter_does_not_hide_the_script(tmp_path):
    interpreter = tmp_path / "opt/venv/bin/python"
    interpreter.parent.mkdir(parents=True)
    interpreter.write_bytes(b"\x7fELF interpreter")
    workdir = tmp_path / "work"
    workdir.mkdir()
    script = workdir / "evaluate.py"
    script.write_text("loss = 1\n")
    spec = evaluator_spec(workdir, f"{interpreter} evaluate.py {{trial_dir}}")
    before = Evaluator.of(spec).id
    interpreter.write_bytes(b"\x7fELF other interpreter")
    assert Evaluator.of(spec).id == before, "files outside workdir are not hashed"
    script.write_text("loss = 2\n")
    assert Evaluator.of(spec).id != before


def test_logs_and_data_the_evaluator_names_do_not_change_evaluator_id(tmp_path):
    (tmp_path / "evaluate.py").write_text("loss = 1\n")
    log, data = tmp_path / "eval.log", tmp_path / "observed.parquet"
    log.write_text("trial 1\n")
    data.write_bytes(b"rows")
    spec = evaluator_spec(tmp_path, "python evaluate.py --data observed.parquet {trial_dir} >> eval.log")
    before = Evaluator.of(spec).id
    log.write_text("trial 1\ntrial 2\n")
    data.write_bytes(b"more rows")
    assert Evaluator.of(spec).id == before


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
    before = Evaluator.of(spec).id
    shared_script.write_text("loss = 2\n")
    assert Evaluator.of(spec).id != before


def test_changing_a_run_var_the_evaluate_command_uses_changes_evaluator_id(tmp_path):
    (tmp_path / "evaluate.py").write_text("loss = 1\n")
    evaluate = "python evaluate.py --data {data_dir} {trial_dir} {result_path}"
    first_data = evaluator_spec(tmp_path, evaluate, {"data_dir": "data_v1"})
    second_data = evaluator_spec(tmp_path, evaluate, {"data_dir": "data_v2"})
    assert Evaluator.of(first_data).id != Evaluator.of(second_data).id


def test_run_vars_the_evaluate_command_does_not_use_leave_evaluator_id_alone(tmp_path):
    (tmp_path / "evaluate.py").write_text("loss = 1\n")
    evaluate = "python evaluate.py {trial_dir} {result_path}"
    without_run_vars = evaluator_spec(tmp_path, evaluate)
    with_model_run_var = evaluator_spec(tmp_path, evaluate, {"world": "london"})
    assert Evaluator.of(with_model_run_var).id == Evaluator.of(without_run_vars).id


def test_script_named_through_a_run_var_is_hashed(tmp_path):
    script = tmp_path / "evaluate.py"
    script.write_text("loss = 1\n")
    spec = evaluator_spec(tmp_path, "python {evaluator} {trial_dir}", {"evaluator": "evaluate.py"})
    before = Evaluator.of(spec).id
    script.write_text("loss = 2\n")
    assert Evaluator.of(spec).id != before


def test_script_is_the_file_past_the_interpreter(workdir):
    evaluator = Evaluator.of(evaluator_spec(workdir, ".venv/bin/python evaluate.py --out {result_path}"))
    assert evaluator.script == workdir.resolve() / "evaluate.py"


def test_script_named_through_a_symlink_keeps_the_link(tmp_path):
    workdir = tmp_path.resolve()
    (workdir / "evaluate_v1.py").write_text("loss = 1\n")
    (workdir / "evaluate.py").symlink_to("evaluate_v1.py")
    evaluator = Evaluator.of(evaluator_spec(workdir, "python evaluate.py --out {result_path}"))
    assert evaluator.script == workdir / "evaluate.py", "job.sh must copy what the command will run when it runs"


def test_no_script_when_the_command_names_no_file_in_workdir(workdir):
    assert Evaluator.of(evaluator_spec(workdir, "/usr/bin/env python -m scorer {result_path}")).script is None


def test_command_fills_run_vars_and_built_ins_shell_quoted(workdir):
    spec = evaluator_spec(workdir, "python evaluate.py --data {data_dir} --out {result_path}", {"data_dir": "a b"})
    command = Evaluator.of(spec).command({"result_path": "/trials/it's/result.json"})
    assert command == """python evaluate.py --data 'a b' --out '/trials/it'"'"'s/result.json'"""
