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
from june_fit.backends import EXIT_CODES_FILE, JobState, JobStatus
from june_fit.fit_spec import FitSpec

RESULT_FILE = "result.json"
MANIFEST_FILE = "manifest.json"
JOB_SCRIPT = "job.sh"
MODEL_FAILURE = "model"
INFRASTRUCTURE_FAILURE = "infrastructure"
TIMEOUT_FAILURE = "timeout"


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
    trial_dir: Path
    job_script: Path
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
        data = json.loads(Path(path).read_text())
    except FileNotFoundError as error:
        raise ResultError(f"no {RESULT_FILE} written") from error
    except (OSError, json.JSONDecodeError) as error:
        raise ResultError(f"{RESULT_FILE} unreadable: {error}") from error
    if not isinstance(data, dict):
        raise ResultError(f"{RESULT_FILE} must be a JSON object")
    status, loss = data.get("status"), data.get("loss")
    if status != "ok":
        raise ResultError(f"evaluator status {status!r}, not 'ok'")
    if isinstance(loss, bool) or not isinstance(loss, (int, float)):
        raise ResultError(f"loss must be a number, got {loss!r}")
    if not math.isfinite(loss):
        raise ResultError(f"loss is not finite: {loss}")
    return Result(float(loss), status, data.get("terms"), data.get("diagnostics"))


def collect(trial_dir: Path, status: JobStatus) -> Outcome:
    """Classify a finished job from its backend state plus result.json.

    succeeded + valid result -> complete; succeeded + bad/missing result or failed -> model;
    timeout -> timeout; unknown (the backend has forgotten the job) -> complete if result.json
    is valid, else infrastructure; any other finished state -> infrastructure.
    """
    if status.state is JobState.UNKNOWN:
        try:
            return Outcome(result=read_result(trial_dir / RESULT_FILE))
        except ResultError:
            pass
    if status.state is JobState.SUCCEEDED:
        try:
            return Outcome(result=read_result(trial_dir / RESULT_FILE))
        except ResultError as error:
            return Outcome(failure_class=MODEL_FAILURE, failure_reason=str(error))
    if status.state is JobState.FAILED:
        return Outcome(failure_class=MODEL_FAILURE, failure_reason=status.reason)
    if status.state is JobState.TIMEOUT:
        return Outcome(failure_class=TIMEOUT_FAILURE, failure_reason=f"timeout: {status.reason}")
    # infra_failed, cancelled (by someone else) and unknown: nothing to do with the params.
    return Outcome(failure_class=INFRASTRUCTURE_FAILURE, failure_reason=f"{status.state.value}: {status.reason}")


def retry_policy(failure_class: str, earlier_classes: list[str], max_retries: int) -> tuple[str, bool]:
    """The failure class to record and whether to retry, given the classes of the Trials it retries.

    Infrastructure failures retry with the same params until max_retries retries have run;
    a TIMEOUT retries once and a second one counts as a Model failure; Model failures never retry.
    """
    if failure_class == TIMEOUT_FAILURE:
        if TIMEOUT_FAILURE in earlier_classes:
            return MODEL_FAILURE, False
        return TIMEOUT_FAILURE, True
    if failure_class == INFRASTRUCTURE_FAILURE:
        return INFRASTRUCTURE_FAILURE, len(earlier_classes) < max_retries
    return MODEL_FAILURE, False


# Leading bytes of native executables (ELF, Mach-O, PE): interpreters, never the evaluator script.
NATIVE_EXECUTABLE_MAGICS = (b"\x7fELF", b"\xfe\xed\xfa", b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"MZ")
SHELL_REDIRECTS = frozenset("<>")


def evaluator_id(spec: FitSpec) -> str:
    """Identifies the evaluator: its command template plus the bytes of its script.

    The script is the first word naming a file under workdir, read through any symlink. A native
    executable that resolves outside workdir is an interpreter (.venv/bin/python) and is passed over;
    paths outside workdir (/opt/venv/bin/python), uv and placeholders never count. Only that one file
    is read, so data files and logs it names (`--data obs.parquet >> eval.log`) do not change the id.
    """
    digest = hashlib.sha256(spec.evaluate.encode())
    script = evaluator_script(spec.workdir.resolve(), spec.evaluate)
    if script is not None:
        digest.update(b"\0" + script.read_bytes())
    return digest.hexdigest()[:16]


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


def trial_dir_for(spec: FitSpec, trial_number: int) -> Path:
    return spec.trial_root / f"trial-{trial_number:04d}"


def builtins_for(spec: FitSpec, trial_dir: Path) -> dict[str, Any]:
    return {
        "trial_dir": str(trial_dir),
        "config_dir": str(trial_dir / "config"),
        "seed": spec.seed,
        "trial_id": trial_dir.name,
    }


def prepare(spec: FitSpec, trial_number: int, values: dict[str, Any], evaluator: str) -> PreparedTrial:
    """Render configs and write manifest.json and job.sh into a new trial dir.

    On a RenderError the trial dir is removed before the error is raised again.
    """
    trial_dir = trial_dir_for(spec, trial_number)
    trial_dir.mkdir(parents=True)
    builtins = builtins_for(spec, trial_dir)
    try:
        report = renderer.render(spec, values, builtins, trial_dir / "config")
    except renderer.RenderError:
        shutil.rmtree(trial_dir, ignore_errors=True)
        raise
    model_version = read_model_version(spec)
    name = job_name(spec, trial_number)
    manifest = {
        "trial_id": builtins["trial_id"],
        "trial_number": trial_number,
        "job_name": name,
        "params": values,
        "seed": spec.seed,
        "config_hash": report.config_hash,
        "evaluator_id": evaluator,
        "model_version": model_version,
    }
    (trial_dir / MANIFEST_FILE).write_text(json.dumps(manifest, indent=2) + "\n")
    job_script = trial_dir / JOB_SCRIPT
    job_script.write_text(job_script_text(spec, builtins))
    job_script.chmod(0o755)
    return PreparedTrial(trial_dir, job_script, name, report.config_hash, model_version)


def format_command(command: str, variables: dict[str, Any]) -> str:
    """Fill {name} placeholders with shell-quoted values."""
    return command.format(**{name: shlex.quote(str(value)) for name, value in variables.items()})


def job_script_text(spec: FitSpec, builtins: dict[str, Any]) -> str:
    """cd to workdir, run, then evaluate only if run exited 0; record both exit codes."""
    variables = {**spec.run_vars, **builtins}
    exit_codes = shlex.quote(str(Path(builtins["trial_dir"]) / EXIT_CODES_FILE))
    return f"""#!/usr/bin/env bash
# june-fit job for {builtins["trial_id"]} of fit '{spec.name}'.
write_exit_codes() {{
    printf '{{"run": %s, "evaluate": %s}}\\n' "$1" "$2" > {exit_codes}.tmp && mv {exit_codes}.tmp {exit_codes}
}}
cd {shlex.quote(str(spec.workdir))} || {{ write_exit_codes 1 null; exit 1; }}
(
{format_command(spec.run, variables)}
)
run_exit=$?
if [ "$run_exit" -ne 0 ]; then
    write_exit_codes "$run_exit" null
    exit "$run_exit"
fi
(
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
            spec.model_version_command, shell=True, cwd=spec.workdir, capture_output=True, text=True, timeout=60
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return f"error: {error}"
    if completed.returncode != 0:
        return f"error: exit {completed.returncode}: {completed.stderr.strip()}"
    return completed.stdout.strip()
