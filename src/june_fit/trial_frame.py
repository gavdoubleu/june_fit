"""TrialFrame: prepare a Trial's dir (configs, manifest.json, job.sh) and read back its result.

result.json contract: {"loss": finite number, "status": "ok", "terms"?: ..., "diagnostics"?: ...}.
"""

from __future__ import annotations

import json
import math
import shlex
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from june_fit import renderer
from june_fit.backends import JobState, JobStatus
from june_fit.evaluator import Evaluator, quote_values
from june_fit.fit_spec import FitSpec, protect_shell_expansions
from june_fit.trial_dir import JobDir, TrialDir
from june_fit.trial_store import TrialRecord

MODEL_FAILURE = "model"
INFRASTRUCTURE_FAILURE = "infrastructure"
RESOURCE_LIMIT_FAILURE = "resource_limit"

DISK_FULL = "disk full"
"""The reason recorded for a failed Trial whose logs say the disk or quota was full; FitLoop stops on it."""
DISK_FULL_MESSAGES = (b"No space left on device", b"Disk quota exceeded")
LOG_TAIL_BYTES = 64 * 1024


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
    """Classify a finished job from its backend state plus result.json, and its logs if it failed.

    A failed job whose stdout or stderr ends with a disk-full message is an Infrastructure failure with reason
    DISK_FULL, whatever its state. Otherwise: succeeded + valid result -> complete; succeeded + bad/missing
    result or failed -> model; resource_limit -> resource_limit; unknown (the backend has forgotten the job)
    -> complete if result.json is valid, else infrastructure; any other finished state -> infrastructure.
    """
    outcome = classify(trial_dir, status)
    if outcome.result is None and logged_disk_full(trial_dir):
        return Outcome(failure_class=INFRASTRUCTURE_FAILURE, failure_reason=DISK_FULL)
    return outcome


def logged_disk_full(job_dir: JobDir) -> bool:
    """Whether the last LOG_TAIL_BYTES of the job's stdout or stderr report a full disk or quota."""
    for log_file in job_dir.log_files:
        try:
            with log_file.open("rb") as log:
                log.seek(0, 2)
                log.seek(max(0, log.tell() - LOG_TAIL_BYTES))
                tail = log.read()
        except OSError:
            continue
        if any(message in tail for message in DISK_FULL_MESSAGES):
            return True
    return False


def classify(trial_dir: JobDir, status: JobStatus) -> Outcome:
    """collect's classification from the backend state and result.json alone."""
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
    if status.state is JobState.RESOURCE_LIMIT:
        return Outcome(failure_class=RESOURCE_LIMIT_FAILURE, failure_reason=f"resource limit: {status.reason}")
    # infra_failed, cancelled (by someone else) and unknown: nothing to do with the params.
    return Outcome(failure_class=INFRASTRUCTURE_FAILURE, failure_reason=f"{status.state.value}: {status.reason}")


def job_name(spec: FitSpec, fit_token: str, trial_number: int) -> str:
    """A new Trial's job name. A Trial already recorded keeps the name it was stored with."""
    return f"jf-{spec.name}-{fit_token}-{trial_number}"


def prepare(
    spec: FitSpec, trial_number: int, values: dict[str, Any], seed: int, evaluator: Evaluator, job_name: str
) -> PreparedTrial:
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
    target = renderer.RenderTarget.trial(spec, trial_dir, seed)
    try:
        report = renderer.render(spec, values, target)
    except renderer.RenderError:
        shutil.rmtree(trial_dir.path, ignore_errors=True)
        raise
    model_version = read_model_version(spec)
    manifest = {
        "trial_id": target.builtins["trial_id"],
        "trial_number": trial_number,
        "job_name": job_name,
        "params": values,
        "seed": seed,
        "config_hash": report.config_hash,
        "evaluator_id": evaluator.id,
        "model_version": model_version,
    }
    trial_dir.manifest.write_text(json.dumps(manifest, indent=2) + "\n")
    trial_dir.evaluator_command.write_text(evaluator.id_command)
    if spec.cleanup is not None:
        trial_dir.cleanup_command.write_text(format_command(spec.cleanup, {**spec.run_vars, **target.builtins}))
    trial_dir.job_script.write_text(job_script_text(spec, trial_dir, target.builtins, evaluator))
    trial_dir.job_script.chmod(0o755)
    return PreparedTrial(trial_dir, job_name, report.config_hash, model_version)


def prepared_evaluator_id(trial_dir: TrialDir) -> str | None:
    """The Evaluator id the Trial was prepared under, from its manifest; None if unreadable or not recorded."""
    try:
        return json.loads(trial_dir.manifest.read_text()).get("evaluator_id")
    except (OSError, ValueError):
        return None


def format_command(command: str, variables: dict[str, Any]) -> str:
    """Fill {name} placeholders with shell-quoted values."""
    return protect_shell_expansions(command).format(**quote_values(variables))


def job_script_text(spec: FitSpec, trial_dir: TrialDir, builtins: dict[str, Any], evaluator: Evaluator) -> str:
    """cd to workdir, run, then evaluate only if run exited 0; record both exit codes.

    With a cleanup command, it runs only if evaluate exited 0, and its exit code is recorded too (ADR-0003).
    """
    variables = {**spec.run_vars, **builtins}
    exit_codes = shlex.quote(str(trial_dir.exit_codes))
    cleanup = None if spec.cleanup is None else format_command(spec.cleanup, variables)
    return f"""#!/usr/bin/env bash
# june-fit job for {builtins["trial_id"]} of fit '{spec.name}'.
{write_exit_codes_function(exit_codes, with_cleanup=cleanup is not None)}
cd {shlex.quote(str(spec.paths.workdir))} || {{ write_exit_codes 1 null; exit 1; }}
(
{format_command(spec.run, variables)}
)
run_exit=$?
if [ "$run_exit" -ne 0 ]; then
    write_exit_codes "$run_exit" null
    exit "$run_exit"
fi
{evaluate_block(evaluator, builtins, trial_dir, cleanup)}"""


def rescore_job_name(spec: FitSpec, fit_token: str, trial_number: int, evaluator: str) -> str:
    return f"{job_name(spec, fit_token, trial_number)}-rescore-{evaluator}"


def prepare_rescore(spec: FitSpec, trial: TrialRecord, evaluator: Evaluator) -> JobDir:
    """Write an evaluate-only job.sh into the Trial's rescore dir for evaluator.

    The evaluator sees the Trial's own trial_dir, config_dir, seed and trial_id; only result_path
    points into the rescore dir, so the Trial's result.json and logs are left as they are.
    """
    trial_dir = TrialDir.of(spec, trial.trial_number)
    rescore_dir = trial_dir.rescore(evaluator.id)
    rescore_dir.path.mkdir(parents=True)
    builtins = {
        **renderer.RenderTarget.trial(spec, trial_dir, trial.seed).builtins,
        "result_path": str(rescore_dir.result),
    }
    rescore_dir.evaluator_command.write_text(evaluator.id_command)
    rescore_dir.job_script.write_text(rescore_script_text(spec, rescore_dir, builtins, evaluator))
    rescore_dir.job_script.chmod(0o755)
    return rescore_dir


def rescore_script_text(spec: FitSpec, rescore_dir: JobDir, builtins: dict[str, Any], evaluator: Evaluator) -> str:
    """cd to workdir and evaluate; the model is not run, so its exit code is recorded as 0."""
    exit_codes = shlex.quote(str(rescore_dir.exit_codes))
    return f"""#!/usr/bin/env bash
# june-fit rescore of {builtins["trial_id"]} of fit '{spec.name}': evaluate only.
{write_exit_codes_function(exit_codes)}
cd {shlex.quote(str(spec.paths.workdir))} || {{ write_exit_codes 0 1; exit 1; }}
{evaluate_block(evaluator, builtins, rescore_dir)}"""


def write_exit_codes_function(exit_codes: str, with_cleanup: bool = False) -> str:
    """A shell function that writes exit_codes.json atomically; with_cleanup adds a third field, null by default."""
    if not with_cleanup:
        return f"""write_exit_codes() {{
    printf '{{"run": %s, "evaluate": %s}}\\n' "$1" "$2" > {exit_codes}.tmp && mv {exit_codes}.tmp {exit_codes}
}}"""
    return f"""write_exit_codes() {{
    printf '{{"run": %s, "evaluate": %s, "cleanup": %s}}\\n' "$1" "$2" "${{3:-null}}" > {exit_codes}.tmp \\
        && mv {exit_codes}.tmp {exit_codes}
}}"""


def evaluate_block(evaluator: Evaluator, builtins: dict[str, Any], job_dir: JobDir, cleanup: str | None = None) -> str:
    """Copy the evaluator script into job_dir (the bytes that ran, for its recorded id), then evaluate.

    A failed copy fails the evaluate step (a Model failure) without running it. With a filled cleanup command,
    a successful evaluate is recorded first, so a job killed during cleanup still has its score; the cleanup then
    runs and its exit code is recorded, while the job's exit status stays evaluate's.
    """
    ending = 'exit "$evaluate_exit"' if cleanup is None else cleanup_block(cleanup)
    script = evaluator.script
    copy_script = "" if script is None else (
        f"cp -- {shlex.quote(str(script))} {shlex.quote(str(job_dir.evaluator_script))}"
        " || { write_exit_codes 0 1; exit 1; }\n"
    )
    return f"""{copy_script}(
{evaluator.command(builtins)}
)
evaluate_exit=$?
write_exit_codes 0 "$evaluate_exit"
{ending}
"""


def cleanup_block(cleanup: str) -> str:
    """The cleanup step, reached only after evaluate exited 0 and that was recorded."""
    return f"""if [ "$evaluate_exit" -ne 0 ]; then
    exit "$evaluate_exit"
fi
(
{cleanup}
)
cleanup_exit=$?
write_exit_codes 0 0 "$cleanup_exit"
exit 0"""


def cleanup_exit(job_dir: JobDir) -> int | None:
    """The cleanup's exit code from the job's exit_codes.json; None if it did not run, or the file predates it."""
    try:
        recorded = json.loads(job_dir.exit_codes.read_text()).get("cleanup")
    except (OSError, ValueError, AttributeError):
        return None
    return recorded if isinstance(recorded, int) and not isinstance(recorded, bool) else None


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
