"""Execution layer: run a Trial's job script and report its state in backend-independent terms.

The job script writes its exit codes ({"run": int, "evaluate": int | null}) to the JobFiles
exit_codes path when it finishes; a backend reads it there to tell success from failure. Backends
honour the paths in JobFiles and build no Trial-dir filename of their own (ADR 0001).
"""

from __future__ import annotations

import enum
import json
import os
import signal
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from june_fit.fit_spec import FitSpec

class JobState(enum.Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    TIMEOUT = "timeout"
    INFRA_FAILED = "infra_failed"
    CANCELLED = "cancelled"
    UNKNOWN = "unknown"

    @property
    def finished(self) -> bool:
        return self not in (JobState.PENDING, JobState.RUNNING)


@dataclass(frozen=True)
class JobFiles:
    """Where a job's script is and where its stdout, stderr and exit codes must go."""

    script: Path
    stdout: Path
    stderr: Path
    exit_codes: Path


@dataclass(frozen=True)
class JobStatus:
    state: JobState
    reason: str = ""


class ExecutionBackend(Protocol):
    def submit(self, job_files: JobFiles, job_name: str) -> str: ...

    def poll(self, job_id: str) -> JobStatus: ...

    def cancel(self, job_id: str) -> None: ...

    def find_by_name(self, job_name: str) -> str | None: ...


def read_exit_codes(path: Path) -> JobStatus | None:
    """The finished state the job script recorded at path, or None if it has not written one."""
    try:
        exit_codes = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    run_exit, evaluate_exit = exit_codes.get("run"), exit_codes.get("evaluate")
    if run_exit != 0:
        return JobStatus(JobState.FAILED, f"run command exited {run_exit}")
    if evaluate_exit != 0:
        return JobStatus(JobState.FAILED, f"evaluate command exited {evaluate_exit}")
    return JobStatus(JobState.SUCCEEDED)


def process_start_time(pid: int) -> str | None:
    """Kernel start time of pid (clock ticks since boot), or None if no such live process.

    A zombie (exited, not yet reaped by its parent) counts as gone.
    """
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return None
    # Field 2 (comm) may contain spaces, so split after its closing parenthesis.
    fields_after_comm = stat.rsplit(")", 1)[1].split()
    if fields_after_comm[0] in ("Z", "X"):
        return None
    return fields_after_comm[19]


class LocalBackend:
    """Runs each job script under bash in its own process group on this machine.

    Job id is '<pid>:<start time>', so a reused pid is never mistaken for the job. A registry
    under state_dir maps job ids and names to job dirs, so a restarted fitter can find them.
    """

    def __init__(self, state_dir: Path):
        self.registry = Path(state_dir) / "local_jobs"
        self.registry.mkdir(parents=True, exist_ok=True)
        self.children: dict[str, subprocess.Popen] = {}

    def submit(self, job_files: JobFiles, job_name: str) -> str:
        job_dir = job_files.script.parent
        with open(job_files.stdout, "ab") as stdout, open(job_files.stderr, "ab") as stderr:
            process = subprocess.Popen(
                ["bash", str(job_files.script)],
                cwd=job_dir,
                stdin=subprocess.DEVNULL,
                stdout=stdout,
                stderr=stderr,
                start_new_session=True,
            )
        job_id = f"{process.pid}:{process_start_time(process.pid)}"
        self.children[job_id] = process
        self.write_record(
            {"job_id": job_id, "job_name": job_name, "job_dir": str(job_dir), "exit_codes": str(job_files.exit_codes)}
        )
        return job_id

    def poll(self, job_id: str) -> JobStatus:
        child = self.children.get(job_id)
        if child is not None and child.poll() is None:
            return JobStatus(JobState.RUNNING)
        if child is None and self.is_alive(job_id):
            return JobStatus(JobState.RUNNING)
        record = self.record(job_id)
        if record is None:
            return JobStatus(JobState.UNKNOWN, f"no record of local job {job_id}")
        if status := read_exit_codes(Path(record["exit_codes"])):
            return status
        if record.get("cancelled"):
            return JobStatus(JobState.CANCELLED, "cancelled by june-fit")
        return JobStatus(JobState.FAILED, "job ended without writing exit codes (killed?)")

    def cancel(self, job_id: str) -> None:
        record = self.record(job_id)
        if record is not None:
            record["cancelled"] = True
            self.write_record(record)
        if self.is_alive(job_id):
            os.killpg(int(job_id.split(":")[0]), signal.SIGTERM)

    def find_by_name(self, job_name: str) -> str | None:
        record = read_record(self.registry / f"{job_name}.json")
        return record.get("job_id") if record else None

    def is_alive(self, job_id: str) -> bool:
        pid, start_time = job_id.split(":", 1)
        return process_start_time(int(pid)) == start_time

    def record(self, job_id: str) -> dict | None:
        for record_path in self.registry.glob("*.json"):
            record = read_record(record_path)
            if record is not None and record.get("job_id") == job_id:
                return record
        return None

    def write_record(self, record: dict) -> None:
        """Write via a temporary file and rename, so a crash never leaves a half-written record."""
        path = self.registry / f"{record['job_name']}.json"
        staging = path.with_name(path.name + ".tmp")
        staging.write_text(json.dumps(record))
        os.replace(staging, path)


def make_backend(spec: FitSpec) -> ExecutionBackend:
    """The backend spec.execution names; fit_spec has already refused any name not in BACKENDS."""
    if spec.execution.backend == "local":
        return LocalBackend(spec.paths.trial_root)
    raise ValueError(f"no factory for execution backend {spec.execution.backend!r}")


def read_record(record_path: Path) -> dict | None:
    """A registry record, or None if it is missing or unreadable (e.g. written by an older crash)."""
    try:
        record = json.loads(record_path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    return record if isinstance(record, dict) else None
