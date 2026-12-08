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
_JOB_SCRIPT = "job.sh"
_MANIFEST_FILE = "manifest.json"
_RESULT_FILE = "result.json"
_EXIT_CODES_FILE = "exit_codes.json"
_STDOUT_FILE = "job.out"
_STDERR_FILE = "job.err"


@dataclass(frozen=True)
class TrialDir:
    path: Path

    @classmethod
    def of(cls, spec: FitSpec, trial_number: int) -> TrialDir:
        return cls(spec.paths.trial_root / f"trial-{trial_number:04d}")

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def config_dir(self) -> Path:
        return self.path / _CONFIG_DIR

    @property
    def job_script(self) -> Path:
        return self.path / _JOB_SCRIPT

    @property
    def manifest(self) -> Path:
        return self.path / _MANIFEST_FILE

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
    def log_files(self) -> tuple[Path, Path]:
        """The job's stderr then stdout, as a failure message lists them."""
        return (self.stderr, self.stdout)

    def job_files(self) -> JobFiles:
        """The paths a backend is handed: it must run, log and read exit codes exactly here."""
        return JobFiles(script=self.job_script, stdout=self.stdout, stderr=self.stderr, exit_codes=self.exit_codes)


def unrecorded_after(spec: FitSpec, last_number: int) -> Iterator[TrialDir]:
    """Existing Trial dirs numbered contiguously from last_number + 1; stops at the first missing one."""
    trial_number = last_number + 1
    while (trial_dir := TrialDir.of(spec, trial_number)).path.exists():
        yield trial_dir
        trial_number += 1
