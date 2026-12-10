"""Layer 2: SlurmBackend and whole fits against fake sbatch / sacct / squeue / scancel shims on PATH."""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml

from fake_slurm import FakeSlurm, locked_state
from june_fit.backends import JobState, SlurmBackend, SlurmError, SlurmUnreachable, SubmitError
from june_fit.cli import main
from june_fit.fit_spec import SlurmSettings
from june_fit.trial_dir import TrialDir
from june_fit.trial_store import TrialStore, now
from test_backends import Submission, write_job, write_script
from test_fit import write_model_fit

SETTINGS = SlurmSettings(time="00:10:00", qos="debug", ntasks=1, extra_args=("--exclusive",))
SETTINGS_FLAGS = ["-q", "debug", "-t", "00:10:00", "-n", "1", "--exclusive"]


class HeldSlurmBackend(SlurmBackend):
    """A SlurmBackend on fake SLURM in hold mode, with FakeBackend's test-side controls: a job runs until finish()."""

    SLURM_END = {JobState.SUCCEEDED: "COMPLETED", JobState.INFRA_FAILED: "NODE_FAIL"}

    def __init__(self, fake: FakeSlurm, state_dir: Path):
        super().__init__(state_dir, SETTINGS, since=now())
        self.fake = fake
        self.job_ids: list[str] = []

    def submit(self, job_files, job_name: str) -> str:
        job_id = super().submit(job_files, job_name)
        self.job_ids.append(job_id)
        return job_id

    def finish(self, job_id: str, state: JobState, reason: str = "", loss: float | None = None) -> None:
        """End a job as SLURM would end it in state; with a loss, the job first writes a valid result file."""
        job_files = self.submission(job_id).job_files
        if loss is not None:
            TrialDir(job_files.script.parent).result.write_text(json.dumps({"status": "ok", "loss": loss}))
        if state is JobState.SUCCEEDED:
            job_files.exit_codes.write_text(json.dumps({"run": 0, "evaluate": 0}))
        self.fake.set_state(job_id, self.SLURM_END[state])

    def submission(self, job_id: str) -> Submission:
        job = self.fake.state()["jobs"][job_id]
        return Submission(job_id, job["name"], TrialDir(Path(job["script"]).parent).job_files())

    def job_names(self) -> list[str]:
        """The names of the jobs this backend submitted; other fits may share the fake."""
        jobs = self.fake.state()["jobs"]
        return [jobs[job_id]["name"] for job_id in self.job_ids]


@pytest.fixture
def fake_slurm(tmp_path, monkeypatch) -> FakeSlurm:
    return FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch)


def slurm_backend(tmp_path) -> SlurmBackend:
    return SlurmBackend(tmp_path / "trials", SETTINGS, since=now())


def wait_until_finished(backend, job_id, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = backend.poll(job_id)
        if status.state.finished:
            return status
        time.sleep(0.02)
    raise AssertionError(f"job {job_id} did not finish")


def test_submit_runs_sbatch_with_exactly_the_expected_argv(tmp_path, fake_slurm):
    files = write_job(tmp_path / "job", run_exit=0, evaluate_exit=0)
    job_id = slurm_backend(tmp_path).submit(files, "jf-toy-abc123-1")
    assert fake_slurm.calls("sbatch") == [[
        "--parsable", "-o", str(files.stdout), "-e", str(files.stderr), "-J", "jf-toy-abc123-1",
        *SETTINGS_FLAGS, str(files.script),
    ]]
    assert fake_slurm.state()["jobs"][job_id]["name"] == "jf-toy-abc123-1"


def test_successful_job_reports_succeeded_with_logs_at_job_files_paths(tmp_path, fake_slurm):
    files = write_job(tmp_path / "job", run_exit=0, evaluate_exit=0)
    backend = slurm_backend(tmp_path)
    status = wait_until_finished(backend, backend.submit(files, "jf-toy-abc123-1"))
    assert status.state is JobState.SUCCEEDED
    assert files.stdout.read_text() == "running\n"


def test_failed_run_reports_failed_from_exit_codes(tmp_path, fake_slurm):
    files = write_job(tmp_path / "job", run_exit=3, evaluate_exit="null")
    backend = slurm_backend(tmp_path)
    status = wait_until_finished(backend, backend.submit(files, "jf-toy-abc123-1"))
    assert (status.state, status.reason) == (JobState.FAILED, "run command exited 3")


def test_poll_many_makes_one_sacct_call_for_all_jobs(tmp_path, fake_slurm):
    backend = slurm_backend(tmp_path)
    job_ids = [
        backend.submit(write_script(tmp_path / f"job{n}", "sleep 30\n"), f"jf-toy-abc123-{n}")
        for n in range(3)
    ]
    statuses = backend.poll_many(job_ids)
    assert {job_id: status.state for job_id, status in statuses.items()} == dict.fromkeys(job_ids, JobState.RUNNING)
    sacct_calls = fake_slurm.calls("sacct")
    assert len(sacct_calls) == 1
    assert sacct_calls[0][sacct_calls[0].index("-j") + 1] == ",".join(job_ids)
    for job_id in job_ids:
        backend.cancel(job_id)


def test_cancel_runs_scancel_and_reports_cancelled_by_june_fit(tmp_path, fake_slurm):
    backend = slurm_backend(tmp_path)
    job_id = backend.submit(write_script(tmp_path / "job", "sleep 30\n"), "jf-toy-abc123-1")
    assert backend.poll(job_id).state is JobState.RUNNING
    backend.cancel(job_id)
    assert fake_slurm.calls("scancel") == [[job_id]]
    status = backend.poll(job_id)
    assert (status.state, status.reason) == (JobState.CANCELLED, "cancelled by june-fit")


def test_cancel_by_someone_else_is_cancelled_with_slurms_reason(tmp_path, fake_slurm):
    backend = slurm_backend(tmp_path)
    job_id = backend.submit(write_script(tmp_path / "job", "sleep 30\n"), "jf-toy-abc123-1")
    fake_slurm.set_state(job_id, "CANCELLED by 0")
    status = backend.poll(job_id)
    assert status.state is JobState.CANCELLED and "CANCELLED by 0" in status.reason
    backend.cancel(job_id)  # the fake does not kill on set_state; stop the sleep


BACKENDS = ["local", "slurm"]


def on_backend(fit_path: Path, backend: str, monkeypatch) -> FakeSlurm | None:
    """Run the fit at fit_path on backend: local as written, or slurm on a fresh fake SLURM beside it, returned."""
    if backend == "local":
        return None
    fake = FakeSlurm.install(fit_path.parent / "fake_slurm", monkeypatch)
    fit = yaml.safe_load(fit_path.read_text())
    fit["execution"].update(backend="slurm", slurm={"time": "00:10:00", "ntasks": 1})
    fit_path.write_text(yaml.safe_dump(fit, sort_keys=False))
    return fake


def write_slurm_fit(root: Path, n_trials: int, **execution) -> Path:
    fit_path = write_model_fit(root, n_trials)
    fit = yaml.safe_load(fit_path.read_text())
    fit["execution"] = {
        "backend": "slurm", "max_concurrent": 1, "poll_interval": 0.02,
        "slurm": {"time": "00:10:00", "qos": "debug", "ntasks": 1}, **execution,
    }
    fit_path.write_text(yaml.safe_dump(fit, sort_keys=False))
    return fit_path


def outcomes(trial_root: Path) -> list[tuple]:
    with TrialStore(trial_root) as store:
        return [
            (trial.trial_number, trial.state, trial.params, trial.failure_class, trial.retry_of)
            for trial in store.trials()
        ]


def test_slurm_fit_matches_local_fit_with_logs_in_each_trial_dir(tmp_path, monkeypatch):
    local_fit = write_model_fit(tmp_path / "local", n_trials=4)
    assert main(["fit", str(local_fit)]) == 0

    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch)
    slurm_fit = write_slurm_fit(tmp_path / "slurm", n_trials=4)
    assert main(["fit", str(slurm_fit)]) == 0

    assert outcomes(tmp_path / "slurm" / "trials") == outcomes(tmp_path / "local" / "trials")
    assert len(fake.calls("sbatch")) == 4
    for trial_dir in sorted((tmp_path / "slurm" / "trials").glob("trial-*")):
        assert "#SBATCH" not in (trial_dir / "job.sh").read_text()
        assert (trial_dir / "result.json").exists()
        logs = TrialDir(trial_dir)
        assert logs.stdout.exists() and logs.stderr.exists(), f"no logs in {trial_dir}"
    sbatch_argv = fake.calls("sbatch")[0]
    assert sbatch_argv[sbatch_argv.index("-J") + 1].startswith("jf-toy-")
    assert sbatch_argv[-1].endswith("trial-0001/job.sh")


@pytest.mark.parametrize(
    "slurm_end, failure_class",
    [
        ("OUT_OF_MEMORY", "resource_limit"),
        ("TIMEOUT", "resource_limit"),
        ("NODE_FAIL", "infrastructure"),
        ("PREEMPTED", "infrastructure"),
        ("CANCELLED by 0", "infrastructure"),
    ],
)
def test_slurm_kills_are_classified_and_retried(tmp_path, monkeypatch, slurm_end, failure_class):
    FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, end_as={2: slurm_end})
    fit_path = write_slurm_fit(tmp_path / "fit", n_trials=3)
    assert main(["fit", str(fit_path)]) == 0
    trials = outcomes(tmp_path / "fit" / "trials")
    killed = trials[1]
    assert killed[1] == "failed" and killed[3] == failure_class
    retry = next(trial for trial in trials if trial[4] is not None)
    assert retry[1] == "complete" and retry[2] == killed[2]


def test_run_command_takes_its_rank_count_from_slurm(tmp_path, monkeypatch):
    """`${SLURM_NTASKS:-4}` is left for the job's shell: SLURM's -n on slurm, the default on local."""
    def ntasks_fit(root: Path, slurm: bool) -> Path:
        fit_path = write_slurm_fit(root, n_trials=1) if slurm else write_model_fit(root, n_trials=1)
        fit = yaml.safe_load(fit_path.read_text())
        fit["execution"]["slurm" if slurm else "backend"] = {"time": "00:10:00", "ntasks": 3} if slurm else "local"
        fit["run"] = 'echo "ranks=${SLURM_NTASKS:-4}" && ' + fit["run"]
        fit_path.write_text(yaml.safe_dump(fit, sort_keys=False))
        return fit_path

    local_fit = ntasks_fit(tmp_path / "local", slurm=False)
    assert main(["validate", str(local_fit)]) == 0
    assert main(["fit", str(local_fit)]) == 0
    assert "ranks=4" in TrialDir(tmp_path / "local" / "trials" / "trial-0001").stdout.read_text()

    FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch)
    slurm_fit = ntasks_fit(tmp_path / "slurm", slurm=True)
    assert main(["fit", str(slurm_fit)]) == 0
    trial_dir = TrialDir(tmp_path / "slurm" / "trials" / "trial-0001")
    assert "${SLURM_NTASKS:-4}" in trial_dir.job_script.read_text()
    assert "ranks=3" in trial_dir.stdout.read_text()


def test_find_by_name_asks_sacct_for_the_users_jobs_of_that_name_since_the_fit_began(tmp_path, fake_slurm):
    backend = slurm_backend(tmp_path)
    job_id = backend.submit(write_script(tmp_path / "job", "sleep 30\n"), "jf-toy-abc123-1")
    assert backend.find_by_name("jf-toy-abc123-1") == job_id
    assert backend.find_by_name("jf-toy-abc123-2") is None
    lookup = fake_slurm.calls("sacct")[0]
    assert {"-X", "--name=jf-toy-abc123-1", "-u", "-S"} <= set(lookup)
    backend.cancel(job_id)


def test_job_adopted_by_name_after_a_crash_before_its_id_was_kept_still_reads_its_exit_codes(
    tmp_path, fake_slurm, monkeypatch
):
    """The fitter dies after sbatch returns but before submit returns: only SLURM knows the job id."""
    files = write_job(tmp_path / "job", run_exit=0, evaluate_exit=0)

    def die_once_submitted(self, record):
        if "job_id" in record:
            raise KeyboardInterrupt("fitter killed")
        return original_write_record(self, record)

    original_write_record = SlurmBackend.write_record
    monkeypatch.setattr(SlurmBackend, "write_record", die_once_submitted)
    with pytest.raises(KeyboardInterrupt):
        slurm_backend(tmp_path).submit(files, "jf-toy-abc123-1")
    monkeypatch.setattr(SlurmBackend, "write_record", original_write_record)

    restarted = slurm_backend(tmp_path)
    job_id = restarted.find_by_name("jf-toy-abc123-1")
    assert job_id is not None
    assert wait_until_finished(restarted, job_id).state is JobState.SUCCEEDED


def test_job_that_finishes_while_sacct_lags_is_pending_not_unknown(tmp_path, monkeypatch):
    """slurmdbd can trail the controller: a quick job may end before sacct has ever heard of it."""
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, sacct_lag=3)
    backend = slurm_backend(tmp_path)
    job_id = backend.submit(write_job(tmp_path / "job", run_exit=0, evaluate_exit=0), "jf-toy-abc123-1")
    while fake.state()["jobs"][job_id]["state"] == "RUNNING":
        time.sleep(0.02)
    states = [backend.poll(job_id).state for _ in range(3)]
    assert states == [JobState.PENDING] * 3
    assert backend.poll(job_id).state is JobState.SUCCEEDED


def test_jobs_missing_past_the_grace_window_are_collected_by_their_result_file(tmp_path, monkeypatch):
    """sacct never hears of any job: a finished job is UNKNOWN, so result.json alone decides its outcome."""
    FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, end_as={2: "NODE_FAIL"}, sacct_lag=10**6)
    monkeypatch.setattr(SlurmBackend, "unknown_grace", 0.0)
    fit_path = write_slurm_fit(tmp_path / "fit", n_trials=3)
    assert main(["fit", str(fit_path)]) == 0
    trials = outcomes(tmp_path / "fit" / "trials")
    assert [(trial[1], trial[3]) for trial in trials] == [
        ("complete", None), ("failed", "infrastructure"), ("complete", None), ("complete", None),
    ]
    retry = next(trial for trial in trials if trial[4] is not None)
    assert retry[2] == trials[1][2]


def test_reattached_job_no_command_knows_is_unknown_at_once(tmp_path, monkeypatch):
    """After a restart there is no submission time to measure a grace window from."""
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, sacct_lag=10**6)
    job_id = slurm_backend(tmp_path).submit(write_job(tmp_path / "job", run_exit=0, evaluate_exit=0), "jf-toy-abc123-1")
    while fake.state()["jobs"][job_id]["state"] == "RUNNING":
        time.sleep(0.02)
    assert slurm_backend(tmp_path).poll(job_id).state is JobState.UNKNOWN


def test_each_poll_makes_at_most_one_sacct_and_one_squeue_call(tmp_path, monkeypatch):
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, hold=True, sacct_lag=1)
    backend = slurm_backend(tmp_path)
    job_ids = [backend.submit(write_script(tmp_path / f"job{n}", "true\n"), f"jf-toy-abc123-{n}") for n in range(3)]

    lagging = backend.poll_many(job_ids)
    assert {status.state for status in lagging.values()} == {JobState.RUNNING}
    assert (len(fake.calls("sacct")), len(fake.calls("squeue"))) == (1, 1)

    listed = backend.poll_many(job_ids)
    assert {status.state for status in listed.values()} == {JobState.RUNNING}
    assert (len(fake.calls("sacct")), len(fake.calls("squeue"))) == (2, 1)


def test_fit_under_sacct_lag_records_no_failures(tmp_path, monkeypatch):
    FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, sacct_lag=5)
    fit_path = write_slurm_fit(tmp_path / "fit", n_trials=3)
    assert main(["fit", str(fit_path)]) == 0
    assert [trial[1] for trial in outcomes(tmp_path / "fit" / "trials")] == ["complete"] * 3


# Robust submit (Phase 8)

TRANSIENT = "sbatch: error: Batch job submission failed: Socket timed out on send/recv operation"
BAD_PARTITION = "sbatch: error: Batch job submission failed: Invalid partition name specified"


class Waits:
    """A backend's wait between sbatch attempts: records each wait, and says Ctrl-C was seen once interrupt_after waits."""

    def __init__(self, interrupt_after: int | None = None):
        self.seconds: list[float] = []
        self.interrupt_after = interrupt_after

    def __call__(self, seconds: float) -> bool:
        self.seconds.append(seconds)
        return self.interrupt_after is not None and len(self.seconds) >= self.interrupt_after


def retrying_backend(tmp_path, waits: Waits | None = None) -> SlurmBackend:
    return SlurmBackend(tmp_path / "trials", SETTINGS, since=now(), wait=waits or Waits())


def name_lookups(fake: FakeSlurm) -> list[list[str]]:
    return [argv for argv in fake.calls("sacct") if any(arg.startswith("--name=") for arg in argv)]


@pytest.mark.parametrize("failures", [1, 4])
def test_transient_sbatch_errors_are_retried_until_the_job_is_submitted(tmp_path, monkeypatch, failures):
    fake = FakeSlurm.install(
        tmp_path / "fake_slurm", monkeypatch, sbatch_errors={n: TRANSIENT for n in range(1, failures + 1)}
    )
    backend = retrying_backend(tmp_path)
    job_id = backend.submit(write_job(tmp_path / "job", 0, 0), "jf-toy-abc123-1")
    assert len(fake.calls("sbatch")) == failures + 1
    assert len(name_lookups(fake)) == failures, "every retry first looks for a job the failed call may have made"
    assert list(fake.state()["jobs"]) == [job_id]
    assert wait_until_finished(backend, job_id).state is JobState.SUCCEEDED


def test_retries_back_off_over_about_five_minutes(tmp_path, monkeypatch):
    FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, sbatch_errors={n: TRANSIENT for n in range(1, 6)})
    waits = Waits()
    with pytest.raises(SubmitError):
        retrying_backend(tmp_path, waits).submit(write_job(tmp_path / "job", 0, 0), "jf-toy-abc123-1")
    assert len(waits.seconds) == 4, "5 attempts"
    assert waits.seconds == sorted(waits.seconds) and waits.seconds[0] < waits.seconds[-1]
    assert 240 <= sum(waits.seconds) <= 360


def test_transient_errors_that_run_out_of_attempts_raise_submit_error_with_sbatch_stderr(tmp_path, monkeypatch):
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, sbatch_errors={n: TRANSIENT for n in range(1, 6)})
    with pytest.raises(SubmitError, match="Socket timed out") as raised:
        retrying_backend(tmp_path).submit(write_job(tmp_path / "job", 0, 0), "jf-toy-abc123-1")
    assert raised.value.stderr == TRANSIENT
    assert len(fake.calls("sbatch")) == 5
    assert fake.state()["jobs"] == {}


def test_permanent_sbatch_error_raises_submit_error_at_once(tmp_path, monkeypatch):
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, sbatch_errors={1: BAD_PARTITION})
    waits = Waits()
    with pytest.raises(SubmitError, match="Invalid partition name") as raised:
        retrying_backend(tmp_path, waits).submit(write_job(tmp_path / "job", 0, 0), "jf-toy-abc123-1")
    assert raised.value.stderr == BAD_PARTITION
    assert len(fake.calls("sbatch")) == 1 and waits.seconds == []


def test_job_accepted_before_sbatch_timed_out_is_adopted_not_duplicated(tmp_path, monkeypatch):
    fake = FakeSlurm.install(
        tmp_path / "fake_slurm", monkeypatch, sbatch_errors={1: TRANSIENT}, accepted_despite_error={1}
    )
    backend = retrying_backend(tmp_path)
    job_id = backend.submit(write_job(tmp_path / "job", 0, 0), "jf-toy-abc123-1")
    assert len(fake.calls("sbatch")) == 1, "the job was found by name, so sbatch is not run again"
    assert list(fake.state()["jobs"]) == [job_id]
    assert wait_until_finished(backend, job_id).state is JobState.SUCCEEDED


def test_failed_name_lookup_never_leads_to_a_second_sbatch(tmp_path, monkeypatch):
    """Without the lookup's answer a retry might duplicate the job, so that attempt only waits."""
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, sbatch_errors={1: TRANSIENT})

    def sacct_down(self, job_name):
        raise SlurmError("sacct exited 1: slurmdbd down")

    monkeypatch.setattr(SlurmBackend, "job_ids_named", sacct_down)
    waits = Waits()
    with pytest.raises(SubmitError, match="slurmdbd down"):
        retrying_backend(tmp_path, waits).submit(write_job(tmp_path / "job", 0, 0), "jf-toy-abc123-1")
    assert len(fake.calls("sbatch")) == 1
    assert len(waits.seconds) == 4


def test_ctrl_c_while_waiting_to_retry_stops_retrying(tmp_path, monkeypatch):
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, sbatch_errors={n: TRANSIENT for n in range(1, 6)})
    with pytest.raises(SubmitError, match="interrupted"):
        retrying_backend(tmp_path, Waits(interrupt_after=1)).submit(
            write_job(tmp_path / "job", 0, 0), "jf-toy-abc123-1"
        )
    assert len(fake.calls("sbatch")) == 1


# Robust submit: gaps Phase 8 left

def test_job_accepted_while_sacct_lags_is_found_by_squeue_not_duplicated(tmp_path, monkeypatch):
    """sbatch timed out after the controller took the job, and slurmdbd has not heard of it yet."""
    fake = FakeSlurm.install(
        tmp_path / "fake_slurm", monkeypatch, hold=True, sacct_lag=10**6,
        sbatch_errors={1: TRANSIENT}, accepted_despite_error={1},
    )
    backend = retrying_backend(tmp_path)
    job_id = backend.submit(write_script(tmp_path / "job", "true\n"), "jf-toy-abc123-1")
    assert len(fake.calls("sbatch")) == 1, "squeue listed the job, so sbatch is not run again"
    assert list(fake.state()["jobs"]) == [job_id]
    assert fake.calls("squeue")[0][-2:] == ["-o", "%i|%T|%j"]


def test_name_lookup_always_asks_squeue_as_well_as_sacct(tmp_path, monkeypatch):
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, hold=True)
    backend = slurm_backend(tmp_path)
    job_id = backend.submit(write_script(tmp_path / "job", "true\n"), "jf-toy-abc123-1")
    assert backend.find_by_name("jf-toy-abc123-1") == job_id
    assert backend.find_by_name("jf-toy-abc123-2") is None
    assert len(fake.calls("squeue")) == 2


def test_name_lookup_prefers_a_live_job_sacct_lags_on_to_an_older_finished_one(tmp_path, monkeypatch):
    """A rescore reuses its job name: an older finished job of that name must not hide a newer queued one."""
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, hold=True)
    backend = slurm_backend(tmp_path)
    older = backend.submit(write_script(tmp_path / "older", "true\n"), "jf-toy-abc123-1-rescore-E")
    fake.set_state(older, "COMPLETED")
    newer = backend.submit(write_script(tmp_path / "newer", "true\n"), "jf-toy-abc123-1-rescore-E")
    set_sacct_misses(fake, newer, 10**6)  # slurmdbd has not heard of it yet
    assert slurm_backend(tmp_path).find_by_name("jf-toy-abc123-1-rescore-E") == newer


def test_name_lookup_with_an_older_job_in_sacct_still_raises_if_squeue_fails(tmp_path, monkeypatch):
    """sacct listing an older job of the name proves nothing about a newer live one only squeue can see."""
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, hold=True)
    backend = slurm_backend(tmp_path)
    older = backend.submit(write_script(tmp_path / "job", "true\n"), "jf-toy-abc123-1-rescore-E")
    fake.set_state(older, "COMPLETED")
    fake.update(down={"squeue": None})
    with pytest.raises(SlurmError, match="squeue exited 1"):
        backend.find_by_name("jf-toy-abc123-1-rescore-E")


@pytest.mark.parametrize("accepted", [False, True])
def test_submit_retry_never_adopts_an_older_job_of_the_same_name(tmp_path, monkeypatch, accepted):
    """A rescore's name repeats: after a transient error only the job this submit made may be adopted."""
    fake = FakeSlurm.install(
        tmp_path / "fake_slurm", monkeypatch, hold=True,
        sbatch_errors={2: TRANSIENT}, accepted_despite_error={2} if accepted else (),
    )
    name = "jf-toy-abc123-1-rescore-E"
    older = retrying_backend(tmp_path).submit(write_script(tmp_path / "older", "true\n"), name)
    backend = retrying_backend(tmp_path)
    backend.cancel(older)
    fake.set_state(older, "CANCELLED")
    job_id = backend.submit(write_script(tmp_path / "newer", "true\n"), name)
    assert job_id != older
    assert len(fake.calls("sbatch")) == (2 if accepted else 3)
    assert backend.poll(job_id).state is JobState.RUNNING


def stale_record(tmp_path, job_id: str, exit_codes: Path) -> None:
    """A record left under job_id by an older job of another name, as SLURM job ids wrap around."""
    exit_codes.parent.mkdir(parents=True, exist_ok=True)
    exit_codes.write_text(json.dumps({"run": 0, "evaluate": 0}))
    registry = tmp_path / "trials" / "slurm_jobs"
    registry.mkdir(parents=True, exist_ok=True)
    (registry / f"{job_id}.json").write_text(json.dumps(
        {"job_id": job_id, "job_name": "jf-toy-old999-3", "exit_codes": str(exit_codes), "cancelled": True}
    ))


def test_a_fresh_submission_replaces_a_stale_record_under_a_reused_job_id(tmp_path, monkeypatch):
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, hold=True)
    stale_record(tmp_path, "1000", tmp_path / "old_trial" / "exit_codes.json")
    backend = slurm_backend(tmp_path)
    files = write_job(tmp_path / "job", run_exit=3, evaluate_exit=0)
    job_id = backend.submit(files, "jf-toy-abc123-1")
    assert job_id == "1000"
    assert backend.record(job_id) == {
        "job_id": "1000", "job_name": "jf-toy-abc123-1", "exit_codes": str(files.exit_codes)
    }
    files.exit_codes.write_text(json.dumps({"run": 3, "evaluate": 0}))
    fake.set_state(job_id, "FAILED")
    assert backend.poll(job_id).state is JobState.FAILED, "its own exit codes, not the old Trial's success"


def test_a_job_adopted_by_name_replaces_a_stale_record_under_a_reused_job_id(tmp_path, monkeypatch):
    """The fitter died between sbatch and keeping the id, and the id once belonged to another job."""
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, hold=True)
    files = write_job(tmp_path / "job", run_exit=3, evaluate_exit=0)
    job_id = slurm_backend(tmp_path).submit(files, "jf-toy-abc123-1")
    stale_record(tmp_path, job_id, tmp_path / "old_trial" / "exit_codes.json")
    restarted = slurm_backend(tmp_path)
    assert restarted.find_by_name("jf-toy-abc123-1") == job_id
    record = restarted.record(job_id)
    assert record["job_name"] == "jf-toy-abc123-1" and record["exit_codes"] == str(files.exit_codes)
    assert "cancelled" not in record
    files.exit_codes.write_text(json.dumps({"run": 3, "evaluate": 0}))
    fake.set_state(job_id, "FAILED")
    assert restarted.poll(job_id).state is JobState.FAILED


def test_name_lookup_that_squeue_cannot_answer_raises_rather_than_say_none(tmp_path, monkeypatch):
    """sacct not listing the job proves nothing under lag; without squeue's answer the lookup does not know."""
    FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, hold=True, sacct_lag=10**6, down={"squeue": None})
    backend = slurm_backend(tmp_path)
    backend.submit(write_script(tmp_path / "job", "true\n"), "jf-toy-abc123-1")
    with pytest.raises(SlurmError, match="squeue exited 1: slurm_load_jobs error"):
        backend.find_by_name("jf-toy-abc123-1")


def test_job_adopted_from_squeue_after_a_crash_still_reads_its_exit_codes(tmp_path, monkeypatch):
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, hold=True, sacct_lag=1)
    files = write_job(tmp_path / "job", run_exit=0, evaluate_exit=0)
    job_id = slurm_backend(tmp_path).submit(files, "jf-toy-abc123-1")
    (tmp_path / "trials" / "slurm_jobs" / f"{job_id}.json").unlink()  # as if the fitter died before keeping it
    restarted = slurm_backend(tmp_path)
    assert restarted.find_by_name("jf-toy-abc123-1") == job_id
    files.exit_codes.write_text(json.dumps({"run": 3, "evaluate": 0}))
    fake.set_state(job_id, "FAILED")
    assert restarted.poll(job_id).state is JobState.FAILED


def test_resume_whose_name_lookup_fails_stops_without_submitting_and_resumes_later(tmp_path, monkeypatch, capsys):
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, sbatch_errors={1: BAD_PARTITION})
    fit_path = write_slurm_fit(tmp_path / "fit", n_trials=1)
    assert main(["fit", str(fit_path)]) == 1
    capsys.readouterr()

    fake.update(down={"sacct": None})
    assert main(["fit", str(fit_path)]) == 1
    assert "Problem talking to the database" in capsys.readouterr().err
    assert [trial[1] for trial in outcomes(tmp_path / "fit" / "trials")] == ["rendered"]
    assert len(fake.calls("sbatch")) == 1

    fake.update()
    assert main(["fit", str(fit_path)]) == 0
    assert [trial[1] for trial in outcomes(tmp_path / "fit" / "trials")] == ["complete"]
    assert len(fake.calls("sbatch")) == 2


def test_permanent_sbatch_error_drains_exits_1_and_the_trial_is_submitted_on_resume(tmp_path, monkeypatch, capsys):
    # Trial 1 runs alone; then Trials 2 and 3 are submitted together and Trial 3's sbatch is refused.
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, sbatch_errors={3: BAD_PARTITION})
    fit_path = write_slurm_fit(tmp_path / "fit", n_trials=3, max_concurrent=2)
    assert main(["fit", str(fit_path)]) == 1
    assert BAD_PARTITION in capsys.readouterr().err
    trials = outcomes(tmp_path / "fit" / "trials")
    assert [trial[1] for trial in trials] == ["complete", "complete", "rendered"], "Trial 2 was drained"
    assert all(trial[3] is None and trial[4] is None for trial in trials), "no failure, no retry"
    assert len(fake.calls("sbatch")) == 3

    assert main(["fit", str(fit_path)]) == 0
    trials = outcomes(tmp_path / "fit" / "trials")
    assert [trial[1] for trial in trials] == ["complete"] * 3
    assert len(fake.calls("sbatch")) == 4


# SLURM commands that hang

@pytest.fixture
def short_timeouts(monkeypatch):
    """Every SLURM call gives up after about a second instead of minutes."""
    monkeypatch.setattr(SlurmBackend, "sbatch_timeout", 1.0)
    monkeypatch.setattr(SlurmBackend, "command_timeout", 1.0)


def test_sbatch_that_hangs_after_taking_the_job_is_adopted_not_duplicated(tmp_path, monkeypatch, short_timeouts):
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, hang={"sbatch": [1]}, accepted_despite_error={1})
    started = time.monotonic()
    job_id = retrying_backend(tmp_path).submit(write_job(tmp_path / "job", 0, 0), "jf-toy-abc123-1")
    assert time.monotonic() - started < 30
    assert len(fake.calls("sbatch")) == 1, "the job was found by name, so sbatch is not run again"
    assert list(fake.state()["jobs"]) == [job_id]


def test_sbatch_that_hangs_without_taking_the_job_is_retried(tmp_path, monkeypatch, short_timeouts):
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, hang={"sbatch": [1]})
    waits = Waits()
    backend = retrying_backend(tmp_path, waits)
    job_id = backend.submit(write_job(tmp_path / "job", 0, 0), "jf-toy-abc123-1")
    assert len(fake.calls("sbatch")) == 2 and len(waits.seconds) == 1
    assert list(fake.state()["jobs"]) == [job_id]
    assert wait_until_finished(backend, job_id).state is JobState.SUCCEEDED


def test_sbatch_that_keeps_hanging_raises_submit_error_saying_so(tmp_path, monkeypatch, short_timeouts):
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, hang={"sbatch": None})
    with pytest.raises(SubmitError, match="sbatch gave no reply in 1 s"):
        retrying_backend(tmp_path).submit(write_job(tmp_path / "job", 0, 0), "jf-toy-abc123-1")
    assert len(fake.calls("sbatch")) == 5
    assert fake.state()["jobs"] == {}


def test_sacct_that_hangs_in_a_poll_leaves_jobs_pending(tmp_path, monkeypatch, short_timeouts):
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, hold=True)
    backend = slurm_backend(tmp_path)
    job_id = backend.submit(write_script(tmp_path / "job", "true\n"), "jf-toy-abc123-1")
    fake.set_state(job_id, "COMPLETED")
    fake.update(hang={"sacct": None})
    status = backend.poll(job_id)
    assert status.state is JobState.PENDING
    assert "sacct gave no reply in 1 s" in status.reason


def test_squeue_that_hangs_in_a_poll_leaves_an_unlisted_job_pending_within_its_grace(
    tmp_path, monkeypatch, short_timeouts
):
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, hold=True, sacct_lag=10**6)
    backend = slurm_backend(tmp_path)
    job_id = backend.submit(write_script(tmp_path / "job", "true\n"), "jf-toy-abc123-1")
    fake.update(hang={"squeue": None})
    assert backend.poll(job_id).state is JobState.PENDING


def test_squeue_that_hangs_in_a_name_lookup_raises(tmp_path, monkeypatch, short_timeouts):
    FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, sacct_lag=10**6, hang={"squeue": None})
    with pytest.raises(SlurmError, match="squeue gave no reply in 1 s"):
        slurm_backend(tmp_path).find_by_name("jf-toy-abc123-1")


def test_sacct_that_hangs_in_a_name_lookup_raises(tmp_path, monkeypatch, short_timeouts):
    FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, hang={"sacct": None})
    with pytest.raises(SlurmError, match="sacct gave no reply in 1 s"):
        slurm_backend(tmp_path).find_by_name("jf-toy-abc123-1")


def test_scancel_that_hangs_still_marks_the_job_cancelled_and_returns(tmp_path, monkeypatch, short_timeouts):
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, hold=True)
    backend = slurm_backend(tmp_path)
    job_id = backend.submit(write_script(tmp_path / "job", "true\n"), "jf-toy-abc123-1")
    fake.update(hang={"scancel": None})
    started = time.monotonic()
    backend.cancel(job_id)
    assert time.monotonic() - started < 30
    assert backend.record(job_id)["cancelled"] is True


@pytest.mark.parametrize("accepted", [False, True])
def test_ctrl_c_during_a_hung_sbatch_detaches_and_resume_neither_loses_nor_duplicates_the_trial(
    tmp_path, monkeypatch, accepted
):
    """Terminal Ctrl-C reaches sbatch too (same process group): it exits, and the fitter detaches at once."""
    fake = FakeSlurm.install(
        tmp_path / "fake_slurm", monkeypatch, hang={"sbatch": [2]}, accepted_despite_error={2} if accepted else ()
    )
    fit_path = write_slurm_fit(tmp_path / "fit", n_trials=2)
    fitter = subprocess.Popen(
        [sys.executable, "-m", "june_fit.cli", "fit", str(fit_path)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
    )
    try:
        deadline = time.monotonic() + 60
        while len(fake.calls("sbatch")) < 2:
            assert time.monotonic() < deadline, "the second sbatch never ran"
            time.sleep(0.05)
        time.sleep(0.5)  # let the hung sbatch reach its sleep
        os.killpg(fitter.pid, signal.SIGINT)
        _, error = fitter.communicate(timeout=30)  # well inside sbatch's own timeout
        assert fitter.returncode == 130, error
        assert "detached" in error
    finally:
        if fitter.poll() is None:
            fitter.kill()
    assert [trial[1] for trial in outcomes(tmp_path / "fit" / "trials")] == ["complete", "rendered"]

    fake.update()
    assert main(["fit", str(fit_path)]) == 0
    assert [trial[1] for trial in outcomes(tmp_path / "fit" / "trials")] == ["complete", "complete"]
    assert len(fake.state()["jobs"]) == 2, "one job per Trial"
    assert len(fake.calls("sbatch")) == (2 if accepted else 3)


# sacct that keeps failing (a command outage)

@pytest.fixture
def short_outage_limits(monkeypatch):
    """sacct or squeue failing without a break warns after 0.3 s and gives up after 1 s, instead of 5 and 30 minutes."""
    monkeypatch.setattr(SlurmBackend, "outage_warn_after", 0.3)
    monkeypatch.setattr(SlurmBackend, "outage_give_up_after", 1.0)


def reporting_backend(tmp_path, lines: list[str]) -> SlurmBackend:
    return SlurmBackend(tmp_path / "trials", SETTINGS, since=now(), report=lines.append)


def test_sacct_that_keeps_failing_warns_once_then_raises_slurm_unreachable(tmp_path, monkeypatch, short_outage_limits):
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, hold=True)
    lines = []
    backend = reporting_backend(tmp_path, lines)
    job_id = backend.submit(write_script(tmp_path / "job", "true\n"), "jf-toy-abc123-1")
    fake.update(down={"sacct": None})
    started = time.monotonic()
    with pytest.raises(SlurmUnreachable, match="Problem talking to the database"):
        while True:
            assert backend.poll(job_id).state is JobState.PENDING
            assert time.monotonic() - started < 30, "sacct kept failing, but the backend never gave up"
            time.sleep(0.05)
    assert time.monotonic() - started >= 1.0
    assert len(lines) == 1 and "sacct has failed without a break for 0.3 s" in lines[0], lines


def test_sacct_that_answers_between_failures_restarts_the_count_and_says_it_is_back(
    tmp_path, monkeypatch, short_outage_limits
):
    monkeypatch.setattr(SlurmBackend, "outage_warn_after", 0.0)  # warn at the first failure
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, hold=True)
    lines = []
    backend = reporting_backend(tmp_path, lines)
    job_id = backend.submit(write_script(tmp_path / "job", "true\n"), "jf-toy-abc123-1")
    fake.update(down={"sacct": [1, 3]})
    assert backend.poll(job_id).state is JobState.PENDING  # fails: the count starts
    time.sleep(0.6)
    assert backend.poll(job_id).state is JobState.RUNNING  # answers: the count stops
    time.sleep(0.6)
    assert backend.poll(job_id).state is JobState.PENDING, "1.2 s since the first failure, but not without a break"
    assert backend.poll(job_id).state is JobState.RUNNING
    assert ["failed" in line for line in lines] == [True, False, True, False], lines
    assert "sacct answers again" in lines[1]


def test_fit_whose_sacct_keeps_failing_stops_without_draining_and_resume_collects_the_trial(
    tmp_path, monkeypatch, capsys, short_outage_limits
):
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, down={"sacct": None})
    fit_path = write_slurm_fit(tmp_path / "fit", n_trials=1)
    assert main(["fit", str(fit_path)]) == 1
    captured = capsys.readouterr()
    assert "sacct has failed without a break for 0.3 s" in captured.out
    assert "Problem talking to the database" in captured.err and "run fit again" in captured.err
    assert [trial[1] for trial in outcomes(tmp_path / "fit" / "trials")] != ["complete"]
    assert fake.calls("scancel") == [], "the job is left running"

    fake.update()
    assert main(["fit", str(fit_path)]) == 0
    assert [trial[1] for trial in outcomes(tmp_path / "fit" / "trials")] == ["complete"]
    assert len(fake.calls("sbatch")) == 1, "the job was collected, not submitted again"


# squeue failing in a poll, and states june-fit does not recognise

def test_reattached_job_sacct_lacks_stays_pending_while_squeue_fails(tmp_path, monkeypatch):
    """A failed squeue is no news: a job sacct does not list yet may still be running, grace or no grace."""
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, hold=True, sacct_lag=10**6)
    job_id = slurm_backend(tmp_path).submit(write_script(tmp_path / "job", "true\n"), "jf-toy-abc123-1")
    fake.update(down={"squeue": None})
    status = slurm_backend(tmp_path).poll(job_id)
    assert status.state is JobState.PENDING
    assert "Unable to contact slurm controller" in status.reason


def test_squeue_that_keeps_failing_for_jobs_sacct_lacks_warns_once_then_raises_slurm_unreachable(
    tmp_path, monkeypatch, short_outage_limits
):
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, hold=True, sacct_lag=10**6)
    lines = []
    backend = reporting_backend(tmp_path, lines)
    job_id = backend.submit(write_script(tmp_path / "job", "true\n"), "jf-toy-abc123-1")
    fake.update(down={"squeue": None})
    started = time.monotonic()
    with pytest.raises(SlurmUnreachable, match="squeue has failed without a break") as raised:
        while True:
            assert backend.poll(job_id).state is JobState.PENDING
            assert time.monotonic() - started < 30, "squeue kept failing, but the backend never gave up"
            time.sleep(0.05)
    assert len(lines) == 1 and "squeue has failed without a break for 0.3 s" in lines[0], lines
    assert "a job sacct does not list cannot be told apart from a lost one" in str(raised.value)
    assert "no job's state can be known" not in str(raised.value), "sacct answered throughout"


def test_squeue_failures_stop_counting_once_squeue_is_not_needed(tmp_path, monkeypatch, short_outage_limits):
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, hold=True, sacct_lag=10**6)
    backend = slurm_backend(tmp_path)
    job_id = backend.submit(write_script(tmp_path / "job", "true\n"), "jf-toy-abc123-1")
    fake.update(down={"squeue": None})
    assert backend.poll(job_id).state is JobState.PENDING  # the count starts
    set_sacct_misses(fake, job_id, 0)
    assert backend.poll(job_id).state is JobState.RUNNING  # sacct lists it: squeue is not asked
    time.sleep(1.2)
    set_sacct_misses(fake, job_id, 10**6)
    assert backend.poll(job_id).state is JobState.PENDING, "a new run of failures, not one 1.2 s long"


def test_warned_squeue_outage_that_is_no_longer_needed_says_its_failures_no_longer_count(
    tmp_path, monkeypatch, short_outage_limits
):
    """squeue was never asked, so it is not said to answer again, but the user is told the warning no longer holds."""
    monkeypatch.setattr(SlurmBackend, "outage_warn_after", 0.0)  # warn at the first failure
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, hold=True, sacct_lag=10**6)
    lines = []
    backend = reporting_backend(tmp_path, lines)
    job_id = backend.submit(write_script(tmp_path / "job", "true\n"), "jf-toy-abc123-1")
    fake.update(down={"squeue": None})
    assert backend.poll(job_id).state is JobState.PENDING
    set_sacct_misses(fake, job_id, 0)
    assert backend.poll(job_id).state is JobState.RUNNING
    assert backend.poll(job_id).state is JobState.RUNNING
    assert len(lines) == 2 and "squeue has failed" in lines[0], lines
    assert "squeue is not needed; its failures no longer count" in lines[1], lines
    assert "answers again" not in lines[1]


def set_sacct_misses(fake: FakeSlurm, job_id: str, misses: int) -> None:
    """Make sacct leave job_id out of its next `misses` listings, as a slurmdbd that falls behind again would."""
    with locked_state(fake.state_path) as state:
        state["jobs"][job_id]["sacct_misses"] = misses


def test_job_adopted_by_name_gets_the_grace_a_fresh_submission_gets(tmp_path, monkeypatch):
    """After a crash between sbatch and keeping the id, the adopted job may not have reached sacct yet."""
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, hold=True, sacct_lag=10**6)
    job_id = slurm_backend(tmp_path).submit(write_script(tmp_path / "job", "true\n"), "jf-toy-abc123-1")
    restarted = slurm_backend(tmp_path)
    assert restarted.find_by_name("jf-toy-abc123-1") == job_id  # squeue lists it while it runs
    fake.set_state(job_id, "COMPLETED")  # now in neither squeue nor, yet, sacct
    assert restarted.poll(job_id).state is JobState.PENDING


def test_unrecognised_state_is_waited_on_and_reported_once(tmp_path, monkeypatch):
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, hold=True)
    lines = []
    backend = reporting_backend(tmp_path, lines)
    job_id = backend.submit(write_script(tmp_path / "job", "true\n"), "jf-toy-abc123-1")
    fake.set_state(job_id, "SOME_NEW_STATE")
    assert [backend.poll(job_id).state for _ in range(3)] == [JobState.RUNNING] * 3
    assert len(lines) == 1 and "SOME_NEW_STATE" in lines[0], lines
    fake.set_state(job_id, "SOME_NEW_STATE by 12")  # the state is its first word, so this is the same one
    assert backend.poll(job_id).state is JobState.RUNNING
    assert len(lines) == 1, lines
    fake.set_state(job_id, "ANOTHER_NEW_STATE")
    assert backend.poll(job_id).state is JobState.RUNNING
    assert len(lines) == 2 and "ANOTHER_NEW_STATE" in lines[1], lines


def test_known_state_with_a_suffix_is_not_reported_as_unrecognised(tmp_path, monkeypatch):
    fake = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, hold=True)
    lines = []
    backend = reporting_backend(tmp_path, lines)
    job_id = backend.submit(write_script(tmp_path / "job", "true\n"), "jf-toy-abc123-1")
    fake.set_state(job_id, "CANCELLED by 1234")
    assert backend.poll(job_id).state is JobState.CANCELLED
    assert lines == []
