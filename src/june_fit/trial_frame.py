"""TrialFrame: prepare a Trial's dir (configs, manifest.json, job.sh) and read back its result.

result.json contract: {"loss": finite number, "status": "ok", "terms"?: ..., "diagnostics"?: ...}.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import shlex
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from june_fit import renderer
from june_fit.backends import JobState, JobStatus
from june_fit.fit_spec import FitSpec
from june_fit.trial_dir import JobDir, TrialDir
from june_fit.trial_store import TrialRecord

MODEL_FAILURE = "model"
INFRASTRUCTURE_FAILURE = "infrastructure"
TIMEOUT_FAILURE = "timeout"


class TrialDirExists(Exception):
    """The next Trial's dir is already there, though no Trial is recorded for it."""


class ResultError(Exception):
    """result.json is missing or does not meet the contract; the message says why."""


@dataclass(frozen=True)
class Result:
    loss: float
    status: str
    terms: Any = None
    diagnostics: Any = None


@dataclass(frozen=True)
class PreparedTrial:
    trial_dir: TrialDir
    job_name: str
    config_hash: str
    model_version: str | None


@dataclass(frozen=True)
class Outcome:
    """How a finished Trial ended: a Result if complete, else a failure class and reason."""

    result: Result | None = None
    failure_class: str | None = None
    failure_reason: str | None = None


def read_result(path: Path) -> Result:
    """Parse result.json; raise ResultError unless status is ok and loss is finite."""
    try:
        path = Path(path)
        data = json.loads(path.read_text())
    except FileNotFoundError as error:
        raise ResultError(f"no {path.name} written") from error
    except (OSError, json.JSONDecodeError) as error:
        raise ResultError(f"{path.name} unreadable: {error}") from error
    if not isinstance(data, dict):
        raise ResultError(f"{path.name} must be a JSON object")
    status, loss = data.get("status"), data.get("loss")
    if status != "ok":
        raise ResultError(f"evaluator status {status!r}, not 'ok'")
    if isinstance(loss, bool) or not isinstance(loss, (int, float)):
        raise ResultError(f"loss must be a number, got {loss!r}")
    if not math.isfinite(loss):
        raise ResultError(f"loss is not finite: {loss}")
    return Result(float(loss), status, data.get("terms"), data.get("diagnostics"))


def collect(trial_dir: JobDir, status: JobStatus) -> Outcome:
    """Classify a finished job from its backend state plus result.json.

    succeeded + valid result -> complete; succeeded + bad/missing result or failed -> model;
    timeout -> timeout; unknown (the backend has forgotten the job) -> complete if result.json
    is valid, else infrastructure; any other finished state -> infrastructure.
    """
    if status.state is JobState.UNKNOWN:
        try:
            return Outcome(result=read_result(trial_dir.result))
        except ResultError:
            pass
    if status.state is JobState.SUCCEEDED:
        try:
            return Outcome(result=read_result(trial_dir.result))
        except ResultError as error:
            return Outcome(failure_class=MODEL_FAILURE, failure_reason=str(error))
    if status.state is JobState.FAILED:
        return Outcome(failure_class=MODEL_FAILURE, failure_reason=status.reason)
    if status.state is JobState.TIMEOUT:
        return Outcome(failure_class=TIMEOUT_FAILURE, failure_reason=f"timeout: {status.reason}")
    # infra_failed, cancelled (by someone else) and unknown: nothing to do with the params.
    return Outcome(failure_class=INFRASTRUCTURE_FAILURE, failure_reason=f"{status.state.value}: {status.reason}")


# Leading bytes of native executables (ELF, Mach-O, PE): interpreters, never the evaluator script.
NATIVE_EXECUTABLE_MAGICS = (b"\x7fELF", b"\xfe\xed\xfa", b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"MZ")
SHELL_REDIRECTS = frozenset("<>")


def evaluator_id(spec: FitSpec) -> str:
    """Identifies the evaluator: its command with run_vars filled in, plus the bytes of its script.

    Built-ins (trial_dir, result_path, ...) stay as placeholders, as they differ per Trial; a run_var
    value it uses (`--data {data_dir}`) counts like a path written into the command.
    The script is the first word naming a file under workdir, read through any symlink. A native
    executable that resolves outside workdir is an interpreter (.venv/bin/python) and is passed over;
    paths outside workdir (/opt/venv/bin/python), uv and placeholders never count. Only that one file
    is read, so the contents of data files and logs it names (`--data obs.parquet >> eval.log`) do not
    change the id.
    """
    evaluate = fill_run_vars(spec.evaluate, spec.run_vars)
    digest = hashlib.sha256(evaluate.encode())
    script = evaluator_script(spec.paths.workdir.resolve(), evaluate)
    if script is not None:
        digest.update(b"\0" + script.read_bytes())
    return digest.hexdigest()[:16]


class _KeepPlaceholders(dict):
    def __missing__(self, name: str) -> str:
        return "{" + name + "}"


def fill_run_vars(command: str, run_vars: dict[str, Any]) -> str:
    """Fill only run_var placeholders, shell-quoted as format_command does; built-ins are left as {name}."""
    return command.format_map(_KeepPlaceholders({name: shlex.quote(str(value)) for name, value in run_vars.items()}))


def evaluator_script(workdir: Path, evaluate: str) -> Path | None:
    lexer = shlex.shlex(evaluate, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    after_redirect = False
    for token in lexer:
        if set(token) <= set("();<>|&"):
            after_redirect = bool(set(token) & SHELL_REDIRECTS)
            continue
        if after_redirect or "{" in token:
            after_redirect = False
            continue
        named = workdir / token
        if not Path(os.path.normpath(named)).is_relative_to(workdir) or not named.is_file():
            continue
        target = named.resolve()
        if not target.is_relative_to(workdir) and is_native_executable(target):
            continue
        return target
    return None


def is_native_executable(path: Path) -> bool:
    with path.open("rb") as file:
        return file.read(4).startswith(NATIVE_EXECUTABLE_MAGICS)


def job_name(spec: FitSpec, trial_number: int) -> str:
    return f"jf-{spec.name}-{trial_number}"


def prepare(spec: FitSpec, trial_number: int, values: dict[str, Any], evaluator: str) -> PreparedTrial:
    """Render configs and write manifest.json and job.sh into a new trial dir.

    On a RenderError the trial dir is removed before the error is raised again. A trial dir
    already there is not touched here: TrialDirExists is raised instead. The next fit's resume
    removes it as a dir rendered but never recorded.
    """
    trial_dir = TrialDir.of(spec, trial_number)
    try:
        trial_dir.path.mkdir(parents=True)
    except FileExistsError as error:
        raise TrialDirExists(
            f"{trial_dir.path} already exists, but no Trial {trial_number} is recorded; move it out of "
            f"{spec.paths.trial_root} to keep it, as the next fit removes unrecorded trial dirs when it resumes"
        ) from error
    target = renderer.RenderTarget.trial(spec, trial_dir)
    try:
        report = renderer.render(spec, values, target)
    except renderer.RenderError:
        shutil.rmtree(trial_dir.path, ignore_errors=True)
        raise
    model_version = read_model_version(spec)
    name = job_name(spec, trial_number)
    manifest = {
        "trial_id": target.builtins["trial_id"],
        "trial_number": trial_number,
        "job_name": name,
        "params": values,
        "seed": spec.seed,
        "config_hash": report.config_hash,
        "evaluator_id": evaluator,
        "model_version": model_version,
    }
    trial_dir.manifest.write_text(json.dumps(manifest, indent=2) + "\n")
    trial_dir.job_script.write_text(job_script_text(spec, trial_dir, target.builtins))
    trial_dir.job_script.chmod(0o755)
    return PreparedTrial(trial_dir, name, report.config_hash, model_version)


def format_command(command: str, variables: dict[str, Any]) -> str:
    """Fill {name} placeholders with shell-quoted values."""
    return command.format(**{name: shlex.quote(str(value)) for name, value in variables.items()})


def job_script_text(spec: FitSpec, trial_dir: TrialDir, builtins: dict[str, Any]) -> str:
    """cd to workdir, run, then evaluate only if run exited 0; record both exit codes."""
    variables = {**spec.run_vars, **builtins}
    exit_codes = shlex.quote(str(trial_dir.exit_codes))
    return f"""#!/usr/bin/env bash
# june-fit job for {builtins["trial_id"]} of fit '{spec.name}'.
{write_exit_codes_function(exit_codes)}
cd {shlex.quote(str(spec.paths.workdir))} || {{ write_exit_codes 1 null; exit 1; }}
(
{format_command(spec.run, variables)}
)
run_exit=$?
if [ "$run_exit" -ne 0 ]; then
    write_exit_codes "$run_exit" null
    exit "$run_exit"
fi
{evaluate_block(spec, variables)}"""


def rescore_job_name(spec: FitSpec, trial_number: int, evaluator: str) -> str:
    return f"{job_name(spec, trial_number)}-rescore-{evaluator}"


def prepare_rescore(spec: FitSpec, trial: TrialRecord, evaluator: str) -> JobDir:
    """Write an evaluate-only job.sh into the Trial's rescore dir for evaluator.

    The evaluator sees the Trial's own trial_dir, config_dir, seed and trial_id; only result_path
    points into the rescore dir, so the Trial's result.json and logs are left as they are.
    """
    trial_dir = TrialDir.of(spec, trial.trial_number)
    rescore_dir = trial_dir.rescore(evaluator)
    rescore_dir.path.mkdir(parents=True)
    builtins = {
        **renderer.RenderTarget.trial(spec, trial_dir).builtins,
        "seed": trial.seed,
        "result_path": str(rescore_dir.result),
    }
    rescore_dir.job_script.write_text(rescore_script_text(spec, rescore_dir, builtins))
    rescore_dir.job_script.chmod(0o755)
    return rescore_dir


def rescore_script_text(spec: FitSpec, rescore_dir: JobDir, builtins: dict[str, Any]) -> str:
    """cd to workdir and evaluate; the model is not run, so its exit code is recorded as 0."""
    variables = {**spec.run_vars, **builtins}
    exit_codes = shlex.quote(str(rescore_dir.exit_codes))
    return f"""#!/usr/bin/env bash
# june-fit rescore of {builtins["trial_id"]} of fit '{spec.name}': evaluate only.
{write_exit_codes_function(exit_codes)}
cd {shlex.quote(str(spec.paths.workdir))} || {{ write_exit_codes 0 1; exit 1; }}
{evaluate_block(spec, variables)}"""


def write_exit_codes_function(exit_codes: str) -> str:
    return f"""write_exit_codes() {{
    printf '{{"run": %s, "evaluate": %s}}\\n' "$1" "$2" > {exit_codes}.tmp && mv {exit_codes}.tmp {exit_codes}
}}"""


def evaluate_block(spec: FitSpec, variables: dict[str, Any]) -> str:
    return f"""(
{format_command(spec.evaluate, variables)}
)
evaluate_exit=$?
write_exit_codes 0 "$evaluate_exit"
exit "$evaluate_exit"
"""


def read_model_version(spec: FitSpec) -> str | None:
    """Output of model_version_command, run in workdir; recorded per Trial, never hashed into the spec."""
    if spec.model_version_command is None:
        return None
    try:
        completed = subprocess.run(
            spec.model_version_command, shell=True, cwd=spec.paths.workdir, capture_output=True, text=True, timeout=60
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return f"error: {error}"
    if completed.returncode != 0:
        return f"error: exit {completed.returncode}: {completed.stderr.strip()}"
    return completed.stdout.strip()
