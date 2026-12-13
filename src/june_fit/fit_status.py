"""What `status` and `best` report: a FitView of every Trial and score, ranked by one evaluator_id.

The running fitter holds the Trial database in exclusive locking mode (one process only on a
network filesystem), so it also publishes a status snapshot, trial_root/status.json, rewritten
atomically whenever the database or its failure streak changes. While a fitter holds the lock,
`status` and `best` read the snapshot; otherwise they read the database, taking the last fitter
run's start time and failure streak from the snapshot it left.

The view holds every Study's Trials; only the budget is the current Study's, as the fitter counts it.
"""

from __future__ import annotations

import json
import os
import sqlite3
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from june_fit import trial_frame, trial_queries
from june_fit.fit_spec import FitSpec
from june_fit.trial_dir import TrialDir
from june_fit.trial_store import (
    DATABASE_FILE,
    FitLock,
    ScoreRecord,
    TrialRecord,
    TrialStore,
    now,
)

if TYPE_CHECKING:  # the ledger pulls in Optuna, which `status` must not wait for
    from june_fit.trial_lifecycle.ledger import TrialLedger

SNAPSHOT_FILE = "status.json"
STATES = ("rendered", "submitted", "complete", "failed", "cancelled")
RUNNING_STATES = ("rendered", "submitted")
DEFAULT_TOP = 10


class FitStatusError(Exception):
    pass


@dataclass(frozen=True)
class FitterRun:
    """The latest fitter run, as its snapshot records it."""

    owner: str
    started_at: str
    updated_at: str
    failures_in_a_row: int


@dataclass(frozen=True)
class FitView:
    trials: list[TrialRecord]
    scores: list[ScoreRecord]
    fitter: FitterRun | None
    source: str
    fit_running: bool
    study_name: str | None  # the current Study; None only from a snapshot older than --new-study


def write_snapshot(trial_root: Path, ledger: TrialLedger, fitter: FitterRun) -> None:
    """Write status.json via a temporary file and rename, so a reader never sees half of it."""
    snapshot = {
        "fitter": asdict(fitter),
        "study_name": ledger.study_name,
        "trials": [asdict(trial) for trial in ledger.reads.trials()],
        "scores": [asdict(score) for score in ledger.reads.scores()],
    }
    path = trial_root / SNAPSHOT_FILE
    staging = path.with_name(f".{SNAPSHOT_FILE}.{os.getpid()}")
    staging.write_text(json.dumps(snapshot))
    os.replace(staging, path)


def read_snapshot(trial_root: Path) -> dict[str, Any] | None:
    try:
        return json.loads((trial_root / SNAPSHOT_FILE).read_text())
    except FileNotFoundError:
        return None


def load_view(spec: FitSpec) -> FitView:
    trial_root = spec.paths.trial_root
    snapshot = read_snapshot(trial_root)
    if FitLock(trial_root).is_held():
        if snapshot is None:
            raise FitStatusError(f"a fitter holds {trial_root / 'fit.lock'} but has not written {SNAPSHOT_FILE} yet")
        return view_from_snapshot(snapshot)
    if not (trial_root / DATABASE_FILE).exists():
        raise FitStatusError(f"no Trial database in {trial_root}")
    try:
        with TrialStore(trial_root) as store:
            trials, scores, current = store.trials(), store.scores(), store.current_study()
    except sqlite3.OperationalError:
        if snapshot is None:
            raise
        return view_from_snapshot(snapshot)  # a fitter started between the lock check and the open
    fitter = FitterRun(**snapshot["fitter"]) if snapshot else None
    study_name = None if current is None else current[0]
    return FitView(trials, scores, fitter, source="database", fit_running=False, study_name=study_name)


def view_from_snapshot(snapshot: dict[str, Any]) -> FitView:
    return FitView(
        trials=[TrialRecord(**trial) for trial in snapshot["trials"]],
        scores=[ScoreRecord(**score) for score in snapshot["scores"]],
        fitter=FitterRun(**snapshot["fitter"]),
        source="snapshot",
        fit_running=True,
        study_name=snapshot.get("study_name"),
    )


def ranked(view: FitView, evaluator_id: str) -> list[dict[str, Any]]:
    return [
        {"trial_number": entry.trial.trial_number, "loss": entry.loss, "params": entry.trial.params}
        for entry in trial_queries.ranked(view.trials, view.scores, evaluator_id)
    ]


def unscored(view: FitView, evaluator_id: str) -> list[int]:
    return [trial.trial_number for trial in trial_queries.unscored(view.trials, view.scores, evaluator_id)]


def hours_elapsed(view: FitView) -> float | None:
    """Hours of the latest fitter run: to now while it runs, else to its last update."""
    if view.fitter is None:
        return None
    end = datetime.now(timezone.utc) if view.fit_running else datetime.fromisoformat(view.fitter.updated_at)
    return (end - datetime.fromisoformat(view.fitter.started_at)).total_seconds() / 3600


def summarise(spec: FitSpec, view: FitView, evaluator_id: str, top: int = DEFAULT_TOP) -> dict[str, Any]:
    counts = Counter(trial.state for trial in view.trials)
    return {
        "fit_name": spec.name,
        "source": view.source,
        "fit_running": view.fit_running,
        "evaluator_id": evaluator_id,
        "study_name": view.study_name,
        "counts": {state: counts[state] for state in STATES},
        "running": [
            {
                "trial_number": trial.trial_number,
                "state": trial.state,
                "job_id": trial.job_id,
                "submitted_at": trial.submitted_at,
                "params": trial.params,
            }
            for trial in view.trials
            if trial.state in RUNNING_STATES
        ],
        "top": ranked(view, evaluator_id)[:top],
        "unscored": unscored(view, evaluator_id),
        "other_evaluators": trial_queries.other_evaluators(view.scores, evaluator_id),
        "failure_streak": view.fitter.failures_in_a_row if view.fitter else None,
        "cleanup_failed": cleanup_failed(spec, view),
        "budget": {
            "complete": trial_queries.study_complete_count(view.trials, view.study_name),
            "n_trials": spec.minimiser.n_trials,
            "hours_elapsed": hours_elapsed(view),
            "max_hours": spec.minimiser.max_hours,
        },
    }


def cleanup_failed(spec: FitSpec, view: FitView) -> list[int]:
    """Complete Trials whose job recorded a failed Cleanup, read from their exit codes (ADR-0003)."""
    return [
        trial.trial_number
        for trial in view.trials
        if trial.state == "complete" and trial_frame.cleanup_exit(TrialDir.of(spec, trial.trial_number))
    ]


def best_summary(view: FitView, evaluator_id: str) -> dict[str, Any]:
    entries = ranked(view, evaluator_id)
    return {
        "evaluator_id": evaluator_id,
        "best": entries[0] if entries else None,
        "unscored": unscored(view, evaluator_id),
        "other_evaluators": trial_queries.other_evaluators(view.scores, evaluator_id),
    }


def format_params(params: dict[str, Any]) -> str:
    return ", ".join(f"{name}={value:.6g}" if isinstance(value, float) else f"{name}={value}" for name, value in params.items())


def format_status(summary: dict[str, Any], fitter: FitterRun | None, is_current_evaluator: bool) -> str:
    if summary["fit_running"]:
        source = f"live snapshot; fitter running as {fitter.owner}, updated {fitter.updated_at}"
    else:
        source = "Trial database; no fitter running"
    evaluator_note = "current evaluate command" if is_current_evaluator else "selected with --evaluator-id"
    budget = summary["budget"]
    n_trials = budget["n_trials"] if budget["n_trials"] is not None else "?"
    hours = "-" if budget["hours_elapsed"] is None else f"{budget['hours_elapsed']:.2f}"
    max_hours = "no max_hours" if budget["max_hours"] is None else f"of max_hours {budget['max_hours']:g}"
    streak = "-" if summary["failure_streak"] is None else summary["failure_streak"]
    study = "" if summary["study_name"] is None else f" (Study '{summary['study_name']}')"
    lines = [
        f"fit '{summary['fit_name']}' ({source})",
        f"evaluator {summary['evaluator_id']} ({evaluator_note})",
        "states: " + "  ".join(f"{state} {count}" for state, count in summary["counts"].items()),
        f"budget{study}: {budget['complete']}/{n_trials} complete Trials, {hours} h ({max_hours})",
        f"failure streak: {streak}",
    ]
    if summary["cleanup_failed"]:
        failed = summary["cleanup_failed"]
        lines.append(f"cleanup failed: {len(failed)} complete Trial(s): {format_numbers(failed)}")
    if summary["running"]:
        lines.append("running:")
        lines.append(f"  {'trial':>5}  {'state':<9}  {'job_id':<24}  submitted_at")
        for entry in summary["running"]:
            lines.append(
                f"  {entry['trial_number']:>5}  {entry['state']:<9}  {entry['job_id'] or '-':<24}  {entry['submitted_at'] or '-'}"
            )
    else:
        lines.append("running: none")
    if summary["top"]:
        lines.append(f"top {len(summary['top'])} by loss:")
        lines.append(f"  {'rank':>4}  {'trial':>5}  {'loss':<12}  params")
        for rank, entry in enumerate(summary["top"], start=1):
            lines.append(f"  {rank:>4}  {entry['trial_number']:>5}  {entry['loss']:<12.6g}  {format_params(entry['params'])}")
    else:
        lines.append("top by loss: no complete Trial scored by this evaluator")
    if summary["unscored"]:
        lines.append(f"unscored by this evaluator: {format_numbers(summary['unscored'])}")
    for other_id, count in summary["other_evaluators"].items():
        lines.append(f"other evaluator {other_id}: {count} score(s) (select with --evaluator-id)")
    return "\n".join(lines)


def format_numbers(numbers: list[int]) -> str:
    return ", ".join(str(number) for number in numbers)


def fitter_run(owner: str, started_at: str, failures_in_a_row: int) -> FitterRun:
    return FitterRun(owner, started_at, now(), failures_in_a_row)
