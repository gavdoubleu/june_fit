"""Fake SLURM (Layer 2): sbatch, sacct, squeue and scancel shims on PATH, backed by a JSON state file.

`FakeSlurm.install(directory, monkeypatch)` writes one shell wrapper per command into directory/bin, puts it
first on PATH and points FAKE_SLURM_STATE at directory/state.json. Each wrapper runs this file with the command
name. `sbatch` starts a detached runner (this file's `_run`) that runs job.sh under bash with stdout and stderr
at the -o / -e paths, then records COMPLETED or FAILED from bash's exit code. The state file records every
call's argv, so tests can check exactly what june-fit asked SLURM.

`end_as` makes the Nth submission (1-based) end in a given State without running job.sh, as SLURM does when it
kills a job for its time or memory limit, loses its node or preempts it. With `hold=True` no job.sh runs at all:
every job stays RUNNING until the test calls `set_state`.

`sacct_lag=N` models slurmdbd lagging behind the controller: each job is missing from the first N `sacct` calls
that ask for it, while `squeue` (which asks the controller) lists it as soon as it is live.

`sbatch_errors={n: stderr}` makes the Nth `sbatch` call (1-based, counting failed calls) print stderr and exit 1.
If n is in `accepted_despite_error`, that call first accepts the job as usual, as when the controller takes a job
but sbatch times out waiting for its reply.

`down={command: calls}` makes those calls of command (1-based, per command; None for every call) print an error
and exit 1, as when slurmdbd or the controller is unreachable. `hang={command: calls}` makes those calls hang
until killed. A hanging sbatch call in `accepted_despite_error` accepts the job first. `update` changes either
knob mid-test.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import signal
import subprocess
import sys
import time
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path

STATE_ENV = "FAKE_SLURM_STATE"
COMMANDS = ("sbatch", "sacct", "squeue", "scancel")
LIVE_STATES = ("PENDING", "RUNNING")
DOWN_ERRORS = {  # what each command prints when the knob `down` strikes it
    "sacct": "sacct: error: Problem talking to the database: Connection refused",
    "squeue": "slurm_load_jobs error: Unable to contact slurm controller (connect failure)",
    "scancel": "scancel: error: Kill job error on job id: Unable to contact slurm controller (connect failure)",
}
HANG_SECONDS = 3600.0  # long past any timeout june-fit gives a SLURM command


@contextlib.contextmanager
def locked_state(state_path: Path):
    """The state dict, read and written back under an exclusive lock, so concurrent shims never lose an update."""
    with open(state_path.with_suffix(".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = json.loads(state_path.read_text())
        yield state
        staging = state_path.with_suffix(".tmp")
        staging.write_text(json.dumps(state, indent=1))
        os.replace(staging, state_path)


class FakeSlurm:
    def __init__(self, directory: Path):
        self.directory = directory
        self.bin = directory / "bin"
        self.state_path = directory / "state.json"

    @classmethod
    def install(
        cls,
        directory: Path,
        monkeypatch,
        end_as: dict[int, str] | None = None,
        hold: bool = False,
        sacct_lag: int = 0,
        sbatch_errors: dict[int, str] | None = None,
        accepted_despite_error: Iterable[int] = (),
        down: dict[str, Iterable[int] | None] | None = None,
        hang: dict[str, Iterable[int] | None] | None = None,
    ) -> FakeSlurm:
        fake = cls(directory)
        fake.bin.mkdir(parents=True)
        state = {
            "next_id": 1000, "submissions": 0, "jobs": {}, "calls": [], "end_as": {}, "hold": hold,
            "sacct_lag": sacct_lag, "sbatch_calls": 0,
            "sbatch_errors": {str(n): stderr for n, stderr in (sbatch_errors or {}).items()},
            "accepted_despite_error": [str(n) for n in accepted_despite_error],
            "down": call_sets(down), "hang": call_sets(hang),
        }
        state["end_as"] = {str(n): end for n, end in (end_as or {}).items()}
        fake.state_path.write_text(json.dumps(state))
        for command in COMMANDS:
            wrapper = fake.bin / command
            wrapper.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{Path(__file__).resolve()}" {command} "$@"\n')
            wrapper.chmod(0o755)
        monkeypatch.setenv("PATH", f"{fake.bin}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setenv(STATE_ENV, str(fake.state_path))
        return fake

    def update(
        self, down: dict[str, Iterable[int] | None] | None = None, hang: dict[str, Iterable[int] | None] | None = None
    ) -> None:
        """Replace the down and hang knobs, e.g. to bring a command back up between two fitter runs."""
        with locked_state(self.state_path) as state:
            state["down"], state["hang"] = call_sets(down), call_sets(hang)

    def state(self) -> dict:
        return json.loads(self.state_path.read_text())

    def calls(self, command: str) -> list[list[str]]:
        return [call[1:] for call in self.state()["calls"] if call[0] == command]

    def set_state(self, job_id: str, slurm_state: str) -> None:
        """Force a job's State, as SLURM would on a kill this fake cannot cause (e.g. a cancel by an admin)."""
        with locked_state(self.state_path) as state:
            state["jobs"][job_id]["state"] = slurm_state


def call_sets(knob: dict[str, Iterable[int] | None] | None) -> dict[str, list[int] | None]:
    """A down or hang knob as JSON: each command's call numbers, or None for every call."""
    return {command: None if calls is None else list(calls) for command, calls in (knob or {}).items()}


def struck(state: dict, knob: str, command: str, call: int) -> bool:
    """Whether the knob (down or hang) strikes this call of command."""
    if command not in state[knob]:
        return False
    calls = state[knob][command]
    return calls is None or call in calls


def option_values(argv: list[str]) -> tuple[dict[str, str], list[str]]:
    """sbatch-style argv as {flag: value} for the flags the fake honours, plus the positional arguments."""
    takes_value = {"-o", "-e", "-J", "-p", "-q", "-A", "-t", "-N", "-n", "-c", "--mem"}
    options, positional, index = {}, [], 0
    while index < len(argv):
        argument = argv[index]
        if argument in takes_value:
            options[argument] = argv[index + 1]
            index += 2
            continue
        if argument.startswith("-"):
            options[argument] = ""
        else:
            positional.append(argument)
        index += 1
    return options, positional


def sbatch(state_path: Path, argv: list[str]) -> int:
    options, positional = option_values(argv)
    script = Path(positional[0])
    if "#SBATCH" in script.read_text():
        print("fake sbatch: job.sh must not carry #SBATCH lines", file=sys.stderr)
        return 1
    with locked_state(state_path) as state:
        state["sbatch_calls"] += 1
        call = str(state["sbatch_calls"])
        error = state["sbatch_errors"].get(call)
        hangs = struck(state, "hang", "sbatch", int(call))
        accepts = (error is None and not hangs) or call in state["accepted_despite_error"]
        if accepts:
            job_id = accept(state, options, script)
    if hangs:
        time.sleep(HANG_SECONDS)
    if error is not None:
        print(error, file=sys.stderr)
        return 1
    print(f"{job_id};fake" if "--parsable" in options else f"Submitted batch job {job_id}")
    return 0


def accept(state: dict, options: dict[str, str], script: Path) -> str:
    """Record a new job in state and, unless it is held or ends as scripted, start its runner; its id."""
    state["submissions"] += 1
    job_id = str(state["next_id"])
    state["next_id"] += 1
    end_as = state["end_as"].get(str(state["submissions"]))
    state["jobs"][job_id] = {
        "name": options.get("-J", script.name),
        "submit": datetime.now().isoformat(timespec="microseconds"),
        "state": end_as or "RUNNING",
        "exit_code": "0:0",
        "script": str(script),
        "stdout": options["-o"],
        "stderr": options["-e"],
        "sacct_misses": state["sacct_lag"],
    }
    if end_as is None and not state["hold"]:
        environment = {**os.environ, "SLURM_JOB_ID": job_id}
        if "-n" in options:
            environment["SLURM_NTASKS"] = options["-n"]
        runner = subprocess.Popen(
            [sys.executable, __file__, "_run", job_id],
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        state["jobs"][job_id]["pgid"] = runner.pid
    elif end_as is not None:
        Path(options["-o"]).touch()
        Path(options["-e"]).touch()
    return job_id


def run_job(state_path: Path, job_id: str) -> int:
    """The runner sbatch starts: run job.sh, then record how it ended unless it was cancelled meanwhile."""
    with locked_state(state_path) as state:  # waits until sbatch has written this job
        job = dict(state["jobs"][job_id])
    with open(job["stdout"], "w") as stdout, open(job["stderr"], "w") as stderr:
        exit_code = subprocess.call(["bash", job["script"]], stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr)
    with locked_state(state_path) as state:
        job = state["jobs"][job_id]
        if job["state"] in LIVE_STATES:
            job["state"] = "COMPLETED" if exit_code == 0 else "FAILED"
            job["exit_code"] = f"{max(exit_code, 0)}:0"
    return 0


SACCT_COLUMNS = {
    "JobID": lambda job_id, job: job_id,
    "JobName": lambda job_id, job: job["name"],
    "State": lambda job_id, job: job["state"],
    "ExitCode": lambda job_id, job: job["exit_code"],
    "Reason": lambda job_id, job: "None",
    "Submit": lambda job_id, job: job["submit"],
}


def sacct(state_path: Path, argv: list[str]) -> int:
    """Lists the jobs named by -j or --name= with -o's columns, leaving out any job still lagging."""
    if "-S" not in argv:
        print("fake sacct: every call must pass -S (sacct looks back only to midnight without it)", file=sys.stderr)
        return 1
    if any(argument.startswith("--name=") for argument in argv) and "-u" not in argv:
        print("fake sacct: a --name lookup must pass -u", file=sys.stderr)
        return 1
    with locked_state(state_path) as state:
        jobs = state["jobs"]
        visible = {job_id: job for job_id, job in jobs.items() if job["sacct_misses"] <= 0}
        asked = job_ids_asked(argv, jobs)
        for job_id in asked:
            if job_id in jobs and job_id not in visible:
                jobs[job_id]["sacct_misses"] -= 1
    columns = argv[argv.index("-o") + 1].split(",")
    for job_id in asked:
        job = visible.get(job_id)
        if job is None:
            continue
        print("|".join(SACCT_COLUMNS[column](job_id, job) for column in columns))
        if "-X" not in argv:
            step = {**job, "state": job["state"].split()[0]}
            print("|".join(SACCT_COLUMNS[column](f"{job_id}.batch", step) for column in columns))
    return 0


def job_ids_asked(argv: list[str], jobs: dict) -> list[str]:
    """The job ids an sacct call names, by -j or by --name= (which, like the real thing here, needs -u)."""
    names = [argument.split("=", 1)[1] for argument in argv if argument.startswith("--name=")]
    if names:
        return [job_id for job_id, job in jobs.items() if job["name"] in names[0].split(",")]
    return argv[argv.index("-j") + 1].split(",") if "-j" in argv else []


def squeue(state_path: Path, argv: list[str]) -> int:
    """Lists every live job as `id|state|name`; only the -h -u -o %i|%T|%j form june-fit uses is accepted."""
    if not {"-h", "-u"} <= set(argv) or "-o" not in argv or argv[argv.index("-o") + 1] != "%i|%T|%j":
        print("fake squeue: expected -h -u <user> -o %i|%T|%j", file=sys.stderr)
        return 1
    jobs = json.loads(state_path.read_text())["jobs"]
    for job_id, job in jobs.items():
        if job["state"] in LIVE_STATES:
            print(f"{job_id}|{job['state']}|{job['name']}")
    return 0


def scancel(state_path: Path, argv: list[str]) -> int:
    with locked_state(state_path) as state:
        for job_id in argv:
            job = state["jobs"].get(job_id)
            if job is None or job["state"] not in LIVE_STATES:
                continue
            job["state"] = f"CANCELLED by {os.getuid()}"
            if "pgid" in job:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(job["pgid"], signal.SIGTERM)
    return 0


def main(argv: list[str]) -> int:
    state_path = Path(os.environ[STATE_ENV])
    command, arguments = argv[0], argv[1:]
    if command == "_run":
        return run_job(state_path, arguments[0])
    with locked_state(state_path) as state:
        state["calls"].append([command, *arguments])
        call = sum(1 for recorded in state["calls"] if recorded[0] == command)
        down = command != "sbatch" and struck(state, "down", command, call)
        hangs = command != "sbatch" and struck(state, "hang", command, call)
    if hangs:  # sbatch handles its own hang, which may come after it took the job
        time.sleep(HANG_SECONDS)
    if down:
        print(DOWN_ERRORS[command], file=sys.stderr)
        return 1
    return {"sbatch": sbatch, "sacct": sacct, "squeue": squeue, "scancel": scancel}[command](state_path, arguments)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
