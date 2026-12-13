"""TrialDir: the on-disk half of a Trial and sole owner of its filenames (ADR 0001).

A TrialDir is a value: it names paths whether or not the dir exists yet.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from june_fit.backends import JobFiles

if TYPE_CHECKING:
    from june_fit.fit_spec import FitSpec

_CONFIG_DIR = "config"
_RESCORE_DIR = "rescore"
_JOB_SCRIPT = "job.sh"
_MANIFEST_FILE = "manifest.json"
_RESULT_FILE = "result.json"
_EXIT_CODES_FILE = "exit_codes.json"
_STDOUT_FILE = "job.out"
_STDERR_FILE = "job.err"
_EVALUATOR_COMMAND_FILE = "evaluator_command"
_EVALUATOR_SCRIPT_FILE = "evaluator_script"
_CLEANUP_COMMAND_FILE = "cleanup_command"


@dataclass(frozen=True)
class JobDir:
    """A dir one job runs in: its script, logs, exit codes and result. A value; the dir need not exist."""

    path: Path

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def job_script(self) -> Path:
        return self.path / _JOB_SCRIPT

    @property
    def result(self) -> Path:
        return self.path / _RESULT_FILE

    @property
    def exit_codes(self) -> Path:
        return self.path / _EXIT_CODES_FILE

    @property
    def stdout(self) -> Path:
        return self.path / _STDOUT_FILE

    @property
    def stderr(self) -> Path:
        return self.path / _STDERR_FILE

    @property
    def evaluator_command(self) -> Path:
        """The id-form evaluate command prepare wrote: what the recorded Evaluator id hashes first."""
        return self.path / _EVALUATOR_COMMAND_FILE

    @property
    def evaluator_script(self) -> Path:
        """The evaluator script's bytes, copied by job.sh just before it evaluates."""
        return self.path / _EVALUATOR_SCRIPT_FILE

    @property
    def log_files(self) -> tuple[Path, Path]:
        """The job's stderr then stdout, as a failure message lists them."""
        return (self.stderr, self.stdout)

    def job_files(self) -> JobFiles:
        """The paths a backend is handed: it must run, log and read exit codes exactly here."""
        return JobFiles(script=self.job_script, stdout=self.stdout, stderr=self.stderr, exit_codes=self.exit_codes)


@dataclass(frozen=True)
class TrialDir(JobDir):
    """A Trial's dir: its job's files plus its rendered configs, manifest and rescores."""

    @classmethod
    def of(cls, spec: FitSpec, trial_number: int) -> TrialDir:
        return cls(spec.paths.trial_root / f"trial-{trial_number:04d}")

    @property
    def config_dir(self) -> Path:
        return self.path / _CONFIG_DIR

    @property
    def manifest(self) -> Path:
        return self.path / _MANIFEST_FILE

    @property
    def cleanup_command(self) -> Path:
        """The filled cleanup command prepare wrote, if the Backend has one; a record only, never hashed (ADR-0003)."""
        return self.path / _CLEANUP_COMMAND_FILE

    def rescore(self, evaluator_id: str) -> JobDir:
        """Where an evaluate-only job by evaluator_id runs, so the Trial's own result and logs are never overwritten."""
        return JobDir(self.path / _RESCORE_DIR / evaluator_id)


def unrecorded_after(spec: FitSpec, last_number: int) -> Iterator[TrialDir]:
    """Existing Trial dirs numbered contiguously from last_number + 1; stops at the first missing one."""
    trial_number = last_number + 1
    while (trial_dir := TrialDir.of(spec, trial_number)).path.exists():
        yield trial_dir
        trial_number += 1
