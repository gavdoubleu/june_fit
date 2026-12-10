"""Layer 1: SLURM output parsing and state mapping, against golden output in tests/fixtures/slurm/.

Most fixtures were captured on NCC; those ending _synthetic are hand-written (see the fixtures' README).
"""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from june_fit.backends import (
    SLURM_KNOWN,
    JobFiles,
    JobState,
    parse_sacct,
    newest_job_id,
    parse_sbatch_job_id,
    parse_squeue,
    queued_job_ids_named,
    sacct_start,
    sbatch_argv,
    sbatch_error_is_transient,
    slurm_job_status,
)

FIXTURES = Path(__file__).parent / "fixtures" / "slurm"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text()


def sacct_row(name: str, job_id: str):
    return parse_sacct(fixture(name))[job_id]


# Captured on NCC (sacct_final.txt, sacct_live.txt).
COMPLETED, FAILED_3, TIMEOUT, OOM, CANCELLED_BY_USER = (
    ("sacct_final.txt", job_id) for job_id in ("1219626", "1219627", "1219628", "1219629", "1219630")
)
PENDING_HELD, RUNNING = ("sacct_live.txt", "1219630"), ("sacct_live.txt", "1219628")


def synthetic(job_id: str) -> tuple[str, str]:
    return ("sacct_states_synthetic.txt", job_id)


def write_exit_codes(tmp_path, run, evaluate) -> Path:
    path = tmp_path / "exit_codes.json"
    path.write_text(json.dumps({"run": run, "evaluate": evaluate}))
    return path


def test_sbatch_parsable_output_gives_job_id():
    assert parse_sbatch_job_id(fixture("sbatch_parsable.txt")) == "1219626"
    assert parse_sbatch_job_id(fixture("sbatch_parsable_cluster_synthetic.txt")) == "4301"


def test_sbatch_argv_puts_logs_name_and_flags_before_the_script(tmp_path):
    files = JobFiles(tmp_path / "job.sh", tmp_path / "out.log", tmp_path / "err.log", tmp_path / "exit_codes.json")
    assert sbatch_argv(files, "jf-toy-abc123-1", ["-t", "04:00:00", "--exclusive"]) == [
        "sbatch", "--parsable",
        "-o", str(tmp_path / "out.log"), "-e", str(tmp_path / "err.log"),
        "-J", "jf-toy-abc123-1",
        "-t", "04:00:00", "--exclusive",
        str(tmp_path / "job.sh"),
    ]


def test_sacct_rows_are_keyed_by_job_id_with_state_exit_code_and_reason():
    rows = parse_sacct(fixture("sacct_final.txt"))
    assert len(rows) == 8
    assert rows["1219630"].state == "CANCELLED by 5169"
    assert rows["1219627"].exit_code == "3:0"
    assert rows["1219629"].exit_code == "0:125"
    assert rows["1219629"].reason == "None"


def test_sacct_steps_are_ignored():
    rows = parse_sacct(fixture("sacct_with_steps.txt"))
    assert set(rows) == {"1219629", "1219631"}
    assert rows["1219629"].state == "OUT_OF_MEMORY"
    assert set(parse_sacct(fixture("sacct_with_steps_running.txt"))) == {"1219631"}


def test_squeue_rows_map_like_sacct_rows(tmp_path):
    rows = parse_squeue(fixture("squeue_states.txt"))
    states = {job_id: slurm_job_status(row, None, False).state for job_id, row in rows.items()}
    assert states == {"1219630": JobState.PENDING, "1219628": JobState.RUNNING, "1219631": JobState.RUNNING}
    assert parse_squeue("\n") == {}


def test_squeue_rows_with_job_names_map_the_same():
    rows = parse_squeue(fixture("squeue_named_synthetic.txt"))
    assert rows["1219630"].state == "PENDING" and rows["1219631"].state == "RUNNING"


def test_queued_jobs_are_found_by_exact_name():
    listing = fixture("squeue_named_synthetic.txt")
    assert queued_job_ids_named(listing, "jf-toy-abc123-1") == ["1219628"]
    assert queued_job_ids_named(listing, "jf-toy-abc123-3") == []
    assert queued_job_ids_named(fixture("squeue_states.txt"), "jf-toy-abc123-1") == []


def test_blank_sacct_output_lists_no_jobs():
    assert parse_sacct("") == {}
    assert parse_sacct("\n\n") == {}


# Requirement 17's table, one row per SLURM State, for a job that wrote no exit codes.
STATE_TABLE = {
    PENDING_HELD: JobState.PENDING,
    synthetic("4101"): JobState.PENDING,  # CONFIGURING
    synthetic("4102"): JobState.PENDING,  # REQUEUED
    synthetic("4103"): JobState.PENDING,  # SUSPENDED
    RUNNING: JobState.RUNNING,
    synthetic("4105"): JobState.RUNNING,  # COMPLETING
    COMPLETED: JobState.FAILED,  # but job.sh never recorded its exit codes
    FAILED_3: JobState.INFRA_FAILED,  # before job.sh could record anything
    TIMEOUT: JobState.RESOURCE_LIMIT,
    synthetic("4109"): JobState.RESOURCE_LIMIT,  # DEADLINE
    OOM: JobState.RESOURCE_LIMIT,
    synthetic("4111"): JobState.INFRA_FAILED,  # NODE_FAIL
    synthetic("4112"): JobState.INFRA_FAILED,  # BOOT_FAIL
    synthetic("4113"): JobState.INFRA_FAILED,  # PREEMPTED
    CANCELLED_BY_USER: JobState.CANCELLED,
    synthetic("4115"): JobState.CANCELLED,  # CANCELLED
}


@pytest.mark.parametrize("source, expected", STATE_TABLE.items())
def test_state_mapping_without_exit_codes(tmp_path, source, expected):
    row = sacct_row(*source)
    assert slurm_job_status(row, tmp_path / "no_exit_codes.json", cancelled_by_june_fit=False).state is expected


@pytest.mark.parametrize("source", [COMPLETED, FAILED_3])
def test_completed_and_failed_defer_to_exit_codes(tmp_path, source):
    row = sacct_row(*source)
    succeeded = slurm_job_status(row, write_exit_codes(tmp_path, 0, 0), cancelled_by_june_fit=False)
    assert succeeded.state is JobState.SUCCEEDED
    failed = slurm_job_status(row, write_exit_codes(tmp_path, 3, None), cancelled_by_june_fit=False)
    assert (failed.state, failed.reason) == (JobState.FAILED, "run command exited 3")


# Every finished State in which SLURM, not the job script, ended the job.
KILLS = [
    TIMEOUT, synthetic("4109"), OOM, synthetic("4111"), synthetic("4112"), synthetic("4113"), CANCELLED_BY_USER,
    synthetic("4115"),
]


@pytest.mark.parametrize("cancelled_by_june_fit", [False, True])
@pytest.mark.parametrize("source", KILLS)
def test_recorded_success_wins_over_any_kill(tmp_path, source, cancelled_by_june_fit):
    """exit_codes.json is the job script's last write, so a kill that came after it cost nothing."""
    exit_codes = write_exit_codes(tmp_path, 0, 0)
    status = slurm_job_status(sacct_row(*source), exit_codes, cancelled_by_june_fit=cancelled_by_june_fit)
    assert status.state is JobState.SUCCEEDED


@pytest.mark.parametrize("source", KILLS)
@pytest.mark.parametrize("run_exit, evaluate_exit", [(137, None), (0, 1)])
def test_slurm_verdict_wins_over_a_recorded_failure(tmp_path, source, run_exit, evaluate_exit):
    exit_codes = write_exit_codes(tmp_path, run_exit, evaluate_exit)
    status = slurm_job_status(sacct_row(*source), exit_codes, cancelled_by_june_fit=False)
    assert status.state is STATE_TABLE[source]


def test_suffixed_state_is_matched_on_its_first_word(tmp_path):
    row = sacct_row(*CANCELLED_BY_USER)
    status = slurm_job_status(row, None, cancelled_by_june_fit=False)
    assert status.state is JobState.CANCELLED
    assert "CANCELLED by 5169" in status.reason


def test_cancel_by_june_fit_is_reported_as_such(tmp_path):
    row = sacct_row(*CANCELLED_BY_USER)
    status = slurm_job_status(row, None, cancelled_by_june_fit=True)
    assert (status.state, status.reason) == (JobState.CANCELLED, "cancelled by june-fit")


def test_resource_limit_reason_names_the_slurm_state(tmp_path):
    row = sacct_row(*OOM)
    assert "OUT_OF_MEMORY" in slurm_job_status(row, None, cancelled_by_june_fit=False).reason


@pytest.mark.parametrize(
    "slurm_state, expected",
    [
        ("REQUEUE_HOLD", JobState.PENDING),
        ("REQUEUE_FED", JobState.PENDING),
        ("SPECIAL_EXIT", JobState.PENDING),
        ("RESV_DEL_HOLD", JobState.PENDING),
        ("STOPPED", JobState.RUNNING),
        ("SIGNALING", JobState.RUNNING),
        ("STAGE_OUT", JobState.RUNNING),
        ("RESIZING", JobState.RUNNING),
    ],
)
def test_states_of_jobs_still_alive_are_not_finished(tmp_path, slurm_state, expected):
    """Held, stopped, signalled or staging-out jobs may still write result.json: retrying them would duplicate the run."""
    row = parse_sacct(f"4400|{slurm_state}|0:0|None\n")["4400"]
    status = slurm_job_status(row, write_exit_codes(tmp_path, 0, 0), cancelled_by_june_fit=False)
    assert status.state is expected


@pytest.mark.parametrize("slurm_state", ["SOME_NEW_STATE", "SOME_NEW_STATE by 12"])
def test_unrecognised_state_is_taken_as_still_running(slurm_state):
    row = parse_sacct(f"4400|{slurm_state}|0:0|None\n")["4400"]
    status = slurm_job_status(row, None, cancelled_by_june_fit=False)
    assert status.state is JobState.RUNNING and not status.state.finished
    assert "SOME_NEW_STATE" in status.reason


@pytest.mark.parametrize("slurm_state", sorted(SLURM_KNOWN))
def test_every_known_state_has_a_mapping(tmp_path, slurm_state):
    """A state counted as known but given no branch would reach the unreachable end of slurm_job_status."""
    row = parse_sacct(f"4400|{slurm_state}|0:0|None\n")["4400"]
    slurm_job_status(row, write_exit_codes(tmp_path, 0, 0), cancelled_by_june_fit=False)


def test_sacct_start_is_local_time_before_the_fit_token_was_made():
    created = datetime(2026, 12, 9, 10, 30, 15, tzinfo=timezone.utc)
    start = datetime.fromisoformat(sacct_start(created.isoformat(timespec="milliseconds")))
    assert start.tzinfo is None
    assert start.astimezone(timezone.utc) < created
    assert created - start.astimezone(timezone.utc) <= timedelta(days=1)


def test_newest_job_by_name_is_the_latest_submitted_even_after_job_ids_wrap():
    assert newest_job_id(fixture("sacct_by_name_wrapped_synthetic.txt"), "jf-toy-abc123-3") == "412"


def test_jobs_submitted_in_the_same_second_are_ordered_by_job_id():
    assert newest_job_id(fixture("sacct_by_name.txt"), "jf-fixture-dup") == "1219633"
    same_second = "999999|jf-x-1|2026-12-09T20:12:16\n1000000|jf-x-1|2026-12-09T20:12:16\n"
    assert newest_job_id(same_second, "jf-x-1") == "1000000"


def test_no_job_of_that_exact_name_is_none():
    assert newest_job_id(fixture("sacct_by_name_wrapped_synthetic.txt"), "jf-toy-abc124-3") is None
    assert newest_job_id(fixture("sacct_by_name_wrapped_synthetic.txt"), "jf-toy-abc123-30") is None
    assert newest_job_id(fixture("sacct_by_name.txt"), "jf-fixture") is None
    assert newest_job_id("", "jf-toy-abc123-3") is None


@pytest.mark.parametrize("stderr", fixture("sbatch_errors_transient_synthetic.txt").splitlines())
def test_known_transient_sbatch_errors_are_transient(stderr):
    assert sbatch_error_is_transient(stderr)


@pytest.mark.parametrize(
    "stderr",
    fixture("sbatch_errors_permanent.txt").splitlines() + fixture("sbatch_errors_permanent_synthetic.txt").splitlines(),
)
def test_permanent_and_unrecognised_sbatch_errors_are_not_transient(stderr):
    assert not sbatch_error_is_transient(stderr)


def test_whole_stderr_of_a_refused_ncc_submit_is_not_transient():
    assert not sbatch_error_is_transient(fixture("sbatch_errors_permanent.txt"))
