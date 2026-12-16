"""Execution layer: run a Trial's job script and report its state in backend-independent terms.

The job script writes its exit codes ({"run": int, "evaluate": int | null}, plus "cleanup": int | null
when the Backend has a Cleanup) to the JobFiles exit_codes path when it finishes; a backend reads run and
evaluate there to tell success from failure. The cleanup code never changes the job's state (ADR-0003). Backends
honour the paths in JobFiles and build no Trial-dir filename of their own (ADR 0001).
"""

from __future__ import annotations

import enum
import getpass
import json
import os
import signal
import subprocess
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from june_fit.fit_spec import Execution, SlurmSettings


class JobState(enum.Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    RESOURCE_LIMIT = "resource_limit"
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

    def poll_many(self, job_ids: Iterable[str]) -> dict[str, JobStatus]:
        """The status of every job in job_ids, keyed by job id: one batch query, made once per poll interval."""
        ...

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

    def poll_many(self, job_ids: Iterable[str]) -> dict[str, JobStatus]:
        """Local jobs cost nothing to poll one at a time."""
        return {job_id: self.poll(job_id) for job_id in job_ids}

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
        write_json(self.registry / f"{record['job_name']}.json", record)


SLURM_FLAGS = (
    ("partition", "-p"),
    ("qos", "-q"),
    ("account", "-A"),
    ("time", "-t"),
    ("nodes", "-N"),
    ("ntasks", "-n"),
    ("cpus_per_task", "-c"),
    ("mem", "--mem"),
)


def sbatch_flags(settings: SlurmSettings) -> list[str]:
    """The sbatch flags for an execution.slurm block: each set field as its flag, then extra_args verbatim."""
    flags = []
    for field_name, flag in SLURM_FLAGS:
        value = getattr(settings, field_name)
        if value is not None:
            flags += [flag, str(value)]
    return flags + list(settings.extra_args)


class SlurmError(Exception):
    """A SLURM command failed in a way the backend cannot work around."""


class SlurmUnreachable(SlurmError):
    """A command outage of sacct, or of squeue while jobs sacct lacks need it, lasted outage_give_up_after seconds."""


class SubmitError(Exception):
    """A job could not be submitted: sbatch refused it, or kept failing transiently. stderr is sbatch's, as is."""

    def __init__(self, message: str, stderr: str = ""):
        self.stderr = stderr
        super().__init__(message)


# Lower-case fragments of the sbatch errors worth retrying: the controller busy, restarting or unreachable.
# Anything else, recognised or not, is permanent: retrying a bad partition only delays saying so.
SBATCH_TRANSIENT_ERRORS = (
    "socket timed out",
    "unable to contact slurm controller",
    "temporarily unable",
    "temporarily unavailable",
    "not responding",
    "standby mode",
    "zero bytes were transmitted or received",
    "gave no reply in",  # june-fit's own: sbatch timed out (run_slurm), and the controller may have taken the job
)


def sbatch_error_is_transient(stderr: str) -> bool:
    """Whether sbatch's stderr says the controller could not take the job just now, so a retry may succeed."""
    stderr = stderr.lower()
    return any(fragment in stderr for fragment in SBATCH_TRANSIENT_ERRORS)


def uninterrupted_sleep(seconds: float) -> bool:
    """The default wait between sbatch attempts: sleep, and never report Ctrl-C."""
    time.sleep(seconds)
    return False


def run_slurm(argv: list[str], timeout: float, cwd: Path | None = None) -> subprocess.CompletedProcess:
    """Run a SLURM command, killing it if it gives no reply in timeout seconds.

    A killed command reads as a failure: returncode None, and a stderr that says so. A controller or slurmdbd
    that never answers must not block the fitter, which then could not poll, keep to max_hours or drain.
    """
    try:
        return subprocess.run(
            argv, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout
        )
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(argv, None, "", f"{argv[0]} gave no reply in {timeout:g} s")


def duration(seconds: float) -> str:
    """seconds for a message: in minutes from one minute up."""
    return f"{seconds / 60:g} min" if seconds >= 60 else f"{seconds:g} s"


def slurm_failure(result: subprocess.CompletedProcess) -> str:
    """What went wrong with a SLURM command that failed or gave no reply, for an error message."""
    if result.returncode is None:
        return result.stderr
    return f"{result.args[0]} exited {result.returncode}: {result.stderr.strip()}"


# Held or requeued jobs wait to run again; stopped, signalled, resizing or staging-out jobs still hold their nodes.
SLURM_PENDING = {
    "PENDING", "CONFIGURING", "REQUEUED", "REQUEUE_HOLD", "REQUEUE_FED", "SPECIAL_EXIT", "RESV_DEL_HOLD", "SUSPENDED",
}
SLURM_RUNNING = {"RUNNING", "COMPLETING", "STOPPED", "SIGNALING", "STAGE_OUT", "RESIZING"}
SLURM_RESOURCE_LIMIT = {"TIMEOUT", "DEADLINE", "OUT_OF_MEMORY"}
SLURM_INFRA_FAILED = {"NODE_FAIL", "BOOT_FAIL", "PREEMPTED"}
SLURM_SCRIPT_DECIDES = {"COMPLETED", "FAILED"}  # the job script's exit_codes.json gives the outcome
SLURM_CANCELLED = {"CANCELLED"}
# Every state slurm_job_status maps; any other is unrecognised, which is how poll_many knows to warn about it.
SLURM_KNOWN = (
    SLURM_PENDING | SLURM_RUNNING | SLURM_SCRIPT_DECIDES | SLURM_RESOURCE_LIMIT | SLURM_INFRA_FAILED | SLURM_CANCELLED
)
SACCT_FIELDS = "JobID,State,ExitCode,Reason"
SACCT_NAME_FIELDS = "JobID,JobName,Submit"
SQUEUE_FORMAT = "%i|%T|%j"  # never with -j: squeue fails the whole call when -j names a purged job
SACCT_START_MARGIN = timedelta(hours=1)  # covers clock skew between this host and the SLURM controller


@dataclass(frozen=True)
class SacctRow:
    state: str
    exit_code: str
    reason: str


def sbatch_argv(job_files: JobFiles, job_name: str, flags: list[str]) -> list[str]:
    """sbatch's argv: logs at the JobFiles paths, the job name, the configured flags, then the script."""
    return [
        "sbatch", "--parsable",
        "-o", str(job_files.stdout), "-e", str(job_files.stderr),
        "-J", job_name,
        *flags,
        str(job_files.script),
    ]


def parse_sbatch_job_id(stdout: str) -> str:
    """The job id from `sbatch --parsable` output: `<id>` or `<id>;<cluster>`."""
    return stdout.strip().split(";", 1)[0]


def parse_sacct(stdout: str) -> dict[str, SacctRow]:
    """`sacct -n -P -o JobID,State,ExitCode,Reason` output keyed by job id; job steps (`<id>.batch`) are ignored."""
    rows = {}
    for line in stdout.splitlines():
        if not line.strip():
            continue
        job_id, state, exit_code, reason = (line.split("|", 3) + ["", "", ""])[:4]
        if "." in job_id:
            continue
        rows[job_id] = SacctRow(state.strip(), exit_code.strip(), reason.strip())
    return rows


def newest_job_id(stdout: str, job_name: str) -> str | None:
    """The most recently submitted job named job_name in `sacct -X -n -P -o JobID,JobName,Submit` output.

    Submit time orders them, not job id, because SLURM job ids wrap around. Submit has whole seconds, so jobs
    submitted in one second are ordered by job id, as a number (shorter first, then digit by digit).
    """
    newest_first = job_ids_named_newest_first(stdout, job_name)
    return newest_first[0] if newest_first else None


def job_ids_named_newest_first(stdout: str, job_name: str) -> list[str]:
    """Every job named job_name in `sacct -X -n -P -o JobID,JobName,Submit` output, newest first, as newest_job_id orders them."""
    matches = []
    for line in stdout.splitlines():
        job_id, name, submitted = (line.split("|", 2) + ["", ""])[:3]
        if job_id.strip() and "." not in job_id and name.strip() == job_name:
            matches.append((submitted.strip(), len(job_id.strip()), job_id.strip()))
    return [job_id for *_, job_id in sorted(matches, reverse=True)]


def parse_squeue(stdout: str) -> dict[str, SacctRow]:
    """`squeue -h -o %i|%T|%j` output keyed by job id, as rows slurm_job_status can map (no exit code or reason)."""
    rows = {}
    for line in stdout.splitlines():
        job_id, state = (line.strip().split("|", 2) + [""])[:2]
        if job_id and state:
            rows[job_id] = SacctRow(state.strip(), "", "")
    return rows


def queued_job_ids_named(stdout: str, job_name: str) -> list[str]:
    """The ids of the jobs named exactly job_name in `squeue -h -o %i|%T|%j` output, in listing order."""
    job_ids = []
    for line in stdout.splitlines():
        job_id, _, name = (line.strip().split("|", 2) + ["", ""])[:3]
        if job_id and name.strip() == job_name:
            job_ids.append(job_id.strip())
    return job_ids


def slurm_state_word(slurm_state: str) -> str:
    """The state itself, without the suffix SLURM may add (e.g. "CANCELLED by 1234" is CANCELLED)."""
    words = slurm_state.split()
    return words[0] if words else ""


def sacct_start(created_at: str) -> str:
    """sacct's -S for a fit whose token was made at created_at (ISO, with zone): local time, a margin earlier."""
    start = datetime.fromisoformat(created_at).astimezone() - SACCT_START_MARGIN
    return start.replace(tzinfo=None).isoformat(timespec="seconds")


def slurm_job_status(row: SacctRow, exit_codes: Path | None, cancelled_by_june_fit: bool) -> JobStatus:
    """Map a sacct row to a JobStatus (requirement 17, as amended on issue #34).

    Once the job has finished, a success the job script recorded wins whatever SLURM says, as on local: the
    script writes exit_codes.json atomically as its last step, so the work was done before any limit, lost node,
    pre-emption or cancel, and SLURM even reports OUT_OF_MEMORY when only some helper process was OOM-killed.
    Otherwise SLURM's verdict wins for kills and the recorded exit codes decide COMPLETED and FAILED. A state not
    in SLURM_KNOWN is taken as still live: calling it finished could retry a Trial whose job is still running in
    its trial dir.
    """
    state = slurm_state_word(row.state)
    described = f"slurm {row.state}" + (f" ({row.reason})" if row.reason not in ("", "None") else "")
    if state not in SLURM_KNOWN:
        return JobStatus(JobState.RUNNING, f"unrecognised SLURM state {row.state!r}, taken as still running")
    if state in SLURM_PENDING:
        return JobStatus(JobState.PENDING, described)
    if state in SLURM_RUNNING:
        return JobStatus(JobState.RUNNING, described)
    recorded = None if exit_codes is None else read_exit_codes(exit_codes)
    if recorded is not None and (recorded.state is JobState.SUCCEEDED or state in SLURM_SCRIPT_DECIDES):
        return recorded
    if state == "COMPLETED":
        return JobStatus(JobState.FAILED, "job ended without writing exit codes (killed?)")
    if state == "FAILED":
        return JobStatus(JobState.INFRA_FAILED, f"{described} before the job script recorded exit codes")
    if state in SLURM_RESOURCE_LIMIT:
        return JobStatus(JobState.RESOURCE_LIMIT, described)
    if state in SLURM_INFRA_FAILED:
        return JobStatus(JobState.INFRA_FAILED, described)
    if state in SLURM_CANCELLED:
        return JobStatus(JobState.CANCELLED, "cancelled by june-fit" if cancelled_by_june_fit else described)
    raise AssertionError(f"SLURM state {state!r} is in SLURM_KNOWN but slurm_job_status has no branch for it")


class CommandOutage:
    """A run of consecutive failures of one SLURM command poll_many relies on, and whether it was warned about.

    The run starts at the first failure, ends when the command answers or is no longer needed, warns once past
    warn_after seconds and raises SlurmUnreachable past give_up_after, so a command that never comes back ends
    the wait rather than prolong it forever. consequence says what its failing costs, for the give-up message.
    """

    def __init__(
        self, command: str, consequence: str, warn_after: float, give_up_after: float, report: Callable[[str], None]
    ):
        self.command = command
        self.consequence = consequence
        self.warn_after = warn_after
        self.give_up_after = give_up_after
        self.report = report
        self.since: float | None = None  # time.monotonic() of the first failure in the current run
        self.warned = False

    def failed(self, reason: str) -> None:
        """Count a failure: warn once past warn_after, raise SlurmUnreachable past give_up_after."""
        failed_at = time.monotonic()
        if self.since is None:
            self.since = failed_at
        failing_for = failed_at - self.since
        if failing_for >= self.give_up_after:
            raise SlurmUnreachable(
                f"{self.command} has failed without a break for {duration(self.give_up_after)}, "
                f"so {self.consequence}; last error: {reason}"
            )
        if failing_for >= self.warn_after and not self.warned:
            self.warned = True
            self.report(
                f"warning: {self.command} has failed without a break for {duration(self.warn_after)}; still polling, "
                f"giving up after {duration(self.give_up_after)}. Last error: {reason}"
            )

    def answered(self) -> None:
        """End the run because the command answered, saying so if it was warned about."""
        self.end(f"{self.command} answers again; polling as usual")

    def not_needed(self, why: str) -> None:
        """End the run because no poll needs the command now, saying why if it was warned about.

        Nothing shows the command is back, but failures that no longer stop a job being known should not count
        towards giving up; a user who saw the warning is told the run ended, so as not to expect the fit to stop.
        """
        self.end(f"{why}, so {self.command} is not needed; its failures no longer count")

    def end(self, message: str) -> None:
        if self.warned:
            self.report(message)
        self.since = None
        self.warned = False


class SlurmBackend:
    """Runs each job through sbatch and polls them all with one sacct call, and one squeue call for any it lacks.

    sacct reads slurmdbd, which can trail the controller: a job sacct does not list yet is asked of squeue,
    and one neither lists is PENDING until unknown_grace seconds after this instance submitted or adopted it by
    name, then UNKNOWN. A job reattached by its recorded id after a restart has no grace. find_by_name asks
    squeue too, and prefers a live job to a finished one. A failed squeue proves nothing, so the jobs sacct did
    not list stay PENDING.

    submit retries transient sbatch errors (sbatch_error_is_transient) up to 5 attempts with backoff,
    adopting a job a failed call made after all; anything else raises SubmitError with sbatch's stderr.
    Every SLURM command is killed if it gives no reply within sbatch_timeout or command_timeout (run_slurm):
    a silent sbatch is a transient error, a silent sacct or squeue a failed one, a silent scancel is ignored.

    A failed sacct leaves every job PENDING, as a brief outage should. Each of sacct and squeue has a
    CommandOutage: once one has failed without a break for outage_warn_after seconds the backend says so
    through report, and past outage_give_up_after poll_many raises SlurmUnreachable, so a slurmdbd or controller
    that never comes back ends the wait rather than prolong it forever. A state poll_many does not recognise is reported once.

    A registry under state_dir/slurm_jobs keeps each job's exit-codes path and whether june-fit cancelled it,
    by job id, so a restarted fitter can map a finished job's state as the one that submitted it would. The
    exit-codes path is also kept by job name, before sbatch runs, so a job adopted by name after the fitter
    died between sbatch and keeping the id maps the same way.
    """

    unknown_grace = 300.0
    submit_delays = (20.0, 40.0, 80.0, 160.0)  # waits between the 5 sbatch attempts: about 5 minutes in all
    sbatch_timeout = 120.0  # seconds before a silent sbatch is killed and its attempt counts as transient
    command_timeout = 60.0  # the same for sacct, squeue and scancel
    outage_warn_after = 300.0  # seconds of sacct or squeue failing without a break before the backend says so
    outage_give_up_after = 1800.0  # ... before poll_many raises SlurmUnreachable

    def __init__(
        self,
        state_dir: Path,
        settings: SlurmSettings,
        since: str,
        wait: Callable[[float], bool] = uninterrupted_sleep,
        report: Callable[[str], None] = print,
    ):
        self.registry = Path(state_dir) / "slurm_jobs"
        self.by_name = self.registry / "by_name"
        self.by_name.mkdir(parents=True, exist_ok=True)
        self.flags = sbatch_flags(settings)
        self.start = sacct_start(since)
        self.submitted_at: dict[str, float] = {}  # job id -> time.monotonic() at submission, this instance only
        self.wait = wait  # sleeps between sbatch attempts; True if Ctrl-C cut it short
        self.report = report
        limits = (self.outage_warn_after, self.outage_give_up_after, report)
        self.sacct_outage = CommandOutage("sacct", "no job's state can be known", *limits)
        self.squeue_outage = CommandOutage(
            "squeue", "a job sacct does not list cannot be told apart from a lost one", *limits
        )
        self.unrecognised_reported: set[tuple[str, str]] = set()  # (job id, state's first word) already reported

    def submit(self, job_files: JobFiles, job_name: str) -> str:
        """Run sbatch, retrying transient errors with backoff; raise SubmitError for any other, or the last one.

        A transient error may come after the controller took the job, so each retry first looks the job up by
        name and adopts it if it is there. Only a job with no record under this name can be the one this submit
        made: a rescore reuses its job name, so an older job of that name, e.g. one Rescorer.start has just
        cancelled, is recorded and passed over. A lookup that fails leaves that unknown, so its attempt is spent
        without running sbatch rather than risk a duplicate job.

        The job's record is written afresh, never kept: SLURM job ids wrap, so a record already under this id
        belongs to some older job.
        """
        write_json(self.by_name / f"{job_name}.json", {"job_name": job_name, "exit_codes": str(job_files.exit_codes)})
        argv = sbatch_argv(job_files, job_name, self.flags)
        job_id, stderr = self.sbatch(argv, job_files)
        lookup_failure = ""
        for delay in self.submit_delays:
            if job_id is not None:
                break
            if not sbatch_error_is_transient(stderr):
                raise SubmitError(f"sbatch refused job {job_name}: {stderr}", stderr)
            if self.wait(delay):
                raise SubmitError(f"retrying sbatch for job {job_name} interrupted by Ctrl-C; last error: {stderr}", stderr)
            try:
                job_id = self.adopt(job_name, [
                    candidate for candidate in self.job_ids_named(job_name)
                    if not self.recorded_under(candidate, job_name)
                ])
            except SlurmError as error:
                lookup_failure = f"; looking the job up by name failed: {error}"
                continue
            lookup_failure = ""
            if job_id is None:
                job_id, stderr = self.sbatch(argv, job_files)
        if job_id is None:
            attempts = len(self.submit_delays) + 1
            raise SubmitError(
                f"could not submit job {job_name} in {attempts} attempts; last sbatch error: {stderr}{lookup_failure}",
                stderr,
            )
        self.submitted_at[job_id] = time.monotonic()
        self.write_record({"job_id": job_id, "job_name": job_name, "exit_codes": str(job_files.exit_codes)})
        return job_id

    def sbatch(self, argv: list[str], job_files: JobFiles) -> tuple[str | None, str]:
        """(job id, "") if sbatch took the job, else (None, its stderr)."""
        try:
            result = run_slurm(argv, self.sbatch_timeout, cwd=job_files.script.parent)
        except OSError as error:  # e.g. no sbatch on PATH: permanent, since no fragment matches
            return None, f"could not run sbatch: {error}"
        if result.returncode is None:
            return None, result.stderr
        if result.returncode != 0:
            return None, result.stderr.strip() or f"sbatch exited {result.returncode} with no message"
        return parse_sbatch_job_id(result.stdout), ""

    def poll(self, job_id: str) -> JobStatus:
        return self.poll_many([job_id])[job_id]

    def poll_many(self, job_ids: Iterable[str]) -> dict[str, JobStatus]:
        """One sacct call for every job, then one squeue call for those sacct does not list."""
        job_ids = list(job_ids)
        if not job_ids:
            return {}
        argv = ["sacct", "-X", "-n", "-P", "-j", ",".join(job_ids), "-o", SACCT_FIELDS, "-S", self.start]
        result = run_slurm(argv, self.command_timeout)
        if result.returncode != 0:
            # No news is not a verdict: leave every job unfinished and ask again next interval, for a while.
            reason = slurm_failure(result)
            self.sacct_outage.failed(reason)
            return {job_id: JobStatus(JobState.PENDING, reason) for job_id in job_ids}
        self.sacct_outage.answered()
        rows = parse_sacct(result.stdout)
        queued, squeue_error = self.ask_squeue([job_id for job_id in job_ids if job_id not in rows])
        rows |= queued
        return {job_id: self.job_status(job_id, rows.get(job_id), squeue_error) for job_id in job_ids}

    def ask_squeue(self, missing: list[str]) -> tuple[dict[str, SacctRow], str | None]:
        """squeue's rows for the jobs sacct did not list, and its error if it failed, counting it in squeue_outage."""
        if not missing:
            self.squeue_outage.not_needed("sacct lists every job")
            return {}, None
        try:
            queued = parse_squeue(self.squeue_listing())
        except SlurmError as error:
            self.squeue_outage.failed(str(error))
            return {}, str(error)
        self.squeue_outage.answered()
        return {job_id: row for job_id, row in queued.items() if job_id in missing}, None

    def job_status(self, job_id: str, row: SacctRow | None, squeue_error: str | None) -> JobStatus:
        """The status of one polled job from its sacct or squeue row, or from the lack of one."""
        if row is None:
            return self.unlisted_status(job_id, squeue_error)
        record = self.record(job_id) or {}
        exit_codes = Path(record["exit_codes"]) if "exit_codes" in record else None
        status = slurm_job_status(row, exit_codes, bool(record.get("cancelled")))
        self.report_unrecognised(job_id, row.state)
        return status

    def report_unrecognised(self, job_id: str, slurm_state: str) -> None:
        """Say once per job and state that a SLURM state was not recognised, since the wait it causes may not end.

        The state is its first word, as slurm_job_status reads it, so a suffix such as "by 1234" is not a new state.
        """
        state = slurm_state_word(slurm_state)
        key = (job_id, state)
        if state not in SLURM_KNOWN and key not in self.unrecognised_reported:
            self.unrecognised_reported.add(key)
            self.report(
                f"warning: job {job_id} is in SLURM state {slurm_state!r}, which june-fit does not recognise; "
                f"waiting for it as if it were running (scancel it to give up on it)"
            )

    def squeue_listing(self) -> str:
        """squeue's listing of this user's jobs the controller knows, as `id|state|name` lines; SlurmError if it fails."""
        argv = ["squeue", "-h", "-u", getpass.getuser(), "-o", SQUEUE_FORMAT]
        result = run_slurm(argv, self.command_timeout)
        if result.returncode != 0:
            raise SlurmError(slurm_failure(result))
        return result.stdout

    def unlisted_status(self, job_id: str, squeue_error: str | None) -> JobStatus:
        """A job sacct does not list and squeue did not list: PENDING while it may still be running, else UNKNOWN.

        A failed squeue proves nothing, so the job may be running, grace or no grace. Otherwise it may still be
        reaching sacct within unknown_grace of being submitted or adopted by this instance.
        """
        if squeue_error is not None:
            return JobStatus(JobState.PENDING, f"not in sacct, and {squeue_error}")
        submitted = self.submitted_at.get(job_id)
        if submitted is not None and time.monotonic() - submitted < self.unknown_grace:
            return JobStatus(JobState.PENDING, f"job {job_id} not yet in sacct or squeue")
        return JobStatus(JobState.UNKNOWN, f"neither sacct nor squeue has a record of job {job_id}")

    def cancel(self, job_id: str) -> None:
        record = self.record(job_id) or {"job_id": job_id}
        record["cancelled"] = True
        self.write_record(record)
        run_slurm(["scancel", job_id], self.command_timeout)  # a failure leaves the job to end as it would have

    def find_by_name(self, job_name: str) -> str | None:
        """The job named job_name this fit should treat as its own, or None if neither sacct nor squeue lists one.

        That is the newest job squeue lists by that name, if any: a live job is the one that may still write
        into its trial dir, and a rescore reuses names, so an older finished job of that name must not hide a
        newer one slurmdbd has not heard of yet. Failing that, the newest sacct lists since the fit began.
        A failed lookup raises SlurmError rather than answer None: None makes the caller submit again.
        """
        return self.adopt(job_name, self.job_ids_named(job_name))

    def job_ids_named(self, job_name: str) -> list[str]:
        """This user's jobs named job_name since the fit began: squeue's (live) first, then sacct's; newest first in each.

        Both are always asked, since sacct reads slurmdbd, which can trail the controller. squeue gives no submit
        time, so its jobs are ordered by sacct's Submit where sacct lists them, else by id as a number. Raises
        SlurmError if either command fails.
        """
        argv = [
            "sacct", "-X", "-n", "-P", f"--name={job_name}", "-u", getpass.getuser(),
            "-o", SACCT_NAME_FIELDS, "-S", self.start,
        ]
        result = run_slurm(argv, self.command_timeout)
        if result.returncode != 0:
            raise SlurmError(slurm_failure(result))
        accounted = job_ids_named_newest_first(result.stdout, job_name)
        queued = set(queued_job_ids_named(self.squeue_listing(), job_name))
        live = [job_id for job_id in accounted if job_id in queued]
        live += sorted(queued - set(live), key=lambda job_id: (len(job_id), job_id), reverse=True)
        return live + [job_id for job_id in accounted if job_id not in queued]

    def adopt(self, job_name: str, candidates: list[str]) -> str | None:
        """Adopt the first of candidates, all jobs named job_name, keeping a record for it; None if there are none.

        A record under its id is kept only if it was written for this name: SLURM job ids wrap, so a record for
        another name belongs to an older job, and the job gets the record its submit wrote by name instead.
        """
        if not candidates:
            return None
        job_id = candidates[0]
        # Adopted now, so as good as submitted now: sacct may not list it yet, as with a fresh submission.
        self.submitted_at.setdefault(job_id, time.monotonic())
        if not self.recorded_under(job_id, job_name):
            submitted = read_record(self.by_name / f"{job_name}.json") or {}
            self.write_record({**submitted, "job_id": job_id, "job_name": job_name})
        return job_id

    def recorded_under(self, job_id: str, job_name: str) -> bool:
        """Whether the registry has a record for job_id written for a job named job_name."""
        return (self.record(job_id) or {}).get("job_name") == job_name

    def record(self, job_id: str) -> dict | None:
        return read_record(self.registry / f"{job_id}.json")

    def write_record(self, record: dict) -> None:
        write_json(self.registry / f"{record['job_id']}.json", record)


def write_json(path: Path, record: dict) -> None:
    """Write via a temporary file and rename, so a crash never leaves a half-written record."""
    staging = path.with_name(path.name + ".tmp")
    staging.write_text(json.dumps(record))
    os.replace(staging, path)


def make_backend(
    execution: Execution,
    trial_root: Path,
    since: str,
    wait: Callable[[float], bool] = uninterrupted_sleep,
    report: Callable[[str], None] = print,
) -> ExecutionBackend:
    """The backend an execution block names (fit_spec has already refused any name not in BACKENDS).

    A fit passes spec.execution, rescore spec.rescore_with(). since is the fit token's creation time: no job of
    this fit was submitted before it. wait sleeps between sbatch attempts and says whether Ctrl-C cut it short.
    report takes the backend's warnings, e.g. that sacct keeps failing.
    """
    if execution.backend == "local":
        return LocalBackend(trial_root)
    if execution.backend == "slurm":
        return SlurmBackend(trial_root, execution.slurm, since, wait, report)
    raise ValueError(f"no factory for execution backend {execution.backend!r}")


def read_record(record_path: Path) -> dict | None:
    """A registry record, or None if it is missing or unreadable (e.g. written by an older crash)."""
    try:
        record = json.loads(record_path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    return record if isinstance(record, dict) else None
