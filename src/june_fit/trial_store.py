"""TrialStore: the SQLite Trial database, the record of truth for every Trial.

Rollback journal (no WAL), synchronous=FULL and exclusive locking, so it is safe on a
network filesystem with one fitter. Trial states only move forward:
rendered -> submitted -> complete | failed | cancelled.
"""

from __future__ import annotations

import fcntl
import json
import os
import secrets
import socket
from collections.abc import Callable, Iterator
from contextlib import contextmanager
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

DATABASE_FILE = "trials.sqlite"
LOCK_FILE = "fit.lock"
TAKEOVER_GUARD_FILE = "fit.lock.takeover"

SCHEMA = """
CREATE TABLE IF NOT EXISTS fit (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    fit_token TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS studies (
    study_name TEXT PRIMARY KEY,
    spec_hash TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS trials (
    id INTEGER PRIMARY KEY,
    trial_number INTEGER NOT NULL UNIQUE,
    optuna_trial_number INTEGER,
    study_name TEXT NOT NULL REFERENCES studies(study_name),
    params TEXT NOT NULL,
    seed INTEGER NOT NULL,
    state TEXT NOT NULL,
    job_id TEXT,
    job_name TEXT NOT NULL,
    retry_of INTEGER REFERENCES trials(id),
    failure_class TEXT,
    failure_reason TEXT,
    config_hash TEXT,
    spec_hash TEXT,
    model_version TEXT,
    host TEXT,
    rendered_at TEXT NOT NULL,
    submitted_at TEXT,
    ended_at TEXT,
    wall_time REAL
);
CREATE TABLE IF NOT EXISTS scores (
    trial_id INTEGER NOT NULL REFERENCES trials(id),
    evaluator_id TEXT NOT NULL,
    loss REAL NOT NULL,
    terms TEXT,
    status TEXT NOT NULL,
    scored_at TEXT NOT NULL,
    UNIQUE (trial_id, evaluator_id)
);
CREATE INDEX IF NOT EXISTS trials_retry_of ON trials(retry_of);
"""

NEXT_STATES = {
    "rendered": {"submitted", "failed", "cancelled"},
    "submitted": {"complete", "failed", "cancelled"},
    "complete": set(),
    "failed": set(),
    "cancelled": set(),
}
FINAL_STATES = frozenset({"complete", "failed", "cancelled"})


class TrialStoreError(Exception):
    pass


class SpecMismatch(TrialStoreError):
    """The fit's spec hash differs from the one its Study was started with."""


class LockHeld(TrialStoreError):
    """Another fitter holds the lockfile in trial_root."""


class FitLock:
    """O_EXCL lockfile holding 'host:pid', so two fitters never drive the same fit.

    A lock left by a dead fitter on this host is reported and taken over; one from another
    host cannot be checked from here, so it is refused and must be deleted by hand.

    Taking over is check-then-unlink-then-create, so it runs under flock on a guard file that
    is never deleted, and the holder is read again inside it: two fitters that both saw the
    same stale holder cannot both take over. Only fitters on the holder's host take over, so
    a host-local flock is enough.
    """

    def __init__(self, trial_root: Path, report: Callable[[str], None] = print):
        self.path = Path(trial_root) / LOCK_FILE
        self.takeover_guard_path = Path(trial_root) / TAKEOVER_GUARD_FILE
        self.host = socket.gethostname()
        self.owner = f"{self.host}:{os.getpid()}"
        self.report = report

    def acquire(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.try_create():
            return
        if not self.is_stale(self.holder()):
            raise self.held_error(self.holder())
        with self.takeover_guard():
            if self.try_create():
                return
            holder = self.holder()
            if not self.is_stale(holder):
                raise self.held_error(holder)
            self.report(f"stale lock {holder} (no such process on this host); taking it over")
            self.path.unlink(missing_ok=True)
            if not self.try_create():
                raise LockHeld(f"fit is locked by {self.holder()} ({self.path})")

    def held_error(self, holder: str) -> LockHeld:
        return LockHeld(f"fit is locked by {holder}; delete {self.path} if that fitter is gone")

    @contextmanager
    def takeover_guard(self) -> Iterator[None]:
        with open(self.takeover_guard_path, "a") as guard_file:
            fcntl.flock(guard_file, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(guard_file, fcntl.LOCK_UN)

    def try_create(self) -> bool:
        try:
            descriptor = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            return False
        with os.fdopen(descriptor, "w") as lock_file:
            lock_file.write(self.owner + "\n")
            lock_file.flush()
            os.fsync(lock_file.fileno())
        return True

    def is_stale(self, holder: str) -> bool:
        """True only if holder is a fitter on this host whose pid is gone."""
        host, _, pid = holder.rpartition(":")
        if host != self.host or not pid.isdigit():
            return False
        try:
            os.kill(int(pid), 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            return False
        return False

    def is_held(self) -> bool:
        """Whether a fitter may be driving this fit: the lockfile exists and is not provably stale."""
        return self.path.exists() and not self.is_stale(self.holder())

    def holder(self) -> str:
        try:
            return self.path.read_text().strip() or "unknown"
        except OSError:
            return "unknown"

    def release(self) -> None:
        if self.holder() == self.owner:
            self.path.unlink(missing_ok=True)

    def __enter__(self) -> FitLock:
        self.acquire()
        return self

    def __exit__(self, *exception) -> None:
        self.release()


@dataclass(frozen=True)
class FitToken:
    """The fit's token, in every job name it submits, and when it was made: the earliest any job can be."""

    token: str
    created_at: str


@dataclass(frozen=True)
class TrialIdentity:
    """Who a Trial is, fixed when it is asked: its numbers, its params and the Trial it retries."""

    trial_number: int
    optuna_trial_number: int
    params: dict[str, Any]
    retry_of: int | None = None


@dataclass(frozen=True)
class TrialRecord:
    id: int
    trial_number: int
    optuna_trial_number: int | None
    study_name: str
    params: dict[str, Any]
    seed: int
    state: str
    job_id: str | None
    job_name: str
    retry_of: int | None
    failure_class: str | None
    failure_reason: str | None
    config_hash: str | None
    spec_hash: str | None
    model_version: str | None
    rendered_at: str
    submitted_at: str | None
    ended_at: str | None


@dataclass(frozen=True)
class ScoreRecord:
    trial_id: int
    evaluator_id: str
    loss: float
    status: str
    scored_at: str


class TrialReads(Protocol):
    """Read-only view of the Trial database: what a ledger hands out so nothing else can write."""

    def fit_token(self) -> FitToken: ...

    def trials(self, study_name: str | None = None) -> list[TrialRecord]: ...

    def trial(self, trial_id: int) -> TrialRecord: ...

    def scores(self) -> list[ScoreRecord]: ...

    def first_score(self, trial_id: int) -> ScoreRecord: ...

    def next_trial_number(self) -> int: ...

    def change_count(self) -> int: ...

    def retry_chain(self, trial_id: int) -> list[TrialRecord]: ...

    def unretried_failures(self, study_name: str | None = None) -> list[TrialRecord]: ...

    def first_trial_number(self, study_name: str) -> int | None: ...


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class TrialStore:
    def __init__(self, trial_root: Path):
        trial_root.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(trial_root / DATABASE_FILE, isolation_level=None)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA journal_mode=DELETE")
        self.connection.execute("PRAGMA synchronous=FULL")
        self.connection.execute("PRAGMA locking_mode=EXCLUSIVE")
        self.connection.execute("PRAGMA foreign_keys=ON")
        self.connection.executescript(SCHEMA)
        # Made with a new database, or when a database from before fit tokens is first opened.
        self.connection.execute(
            "INSERT OR IGNORE INTO fit (id, fit_token, created_at) VALUES (1, ?, ?)", (secrets.token_hex(3), now())
        )

    def close(self) -> None:
        self.connection.close()

    def __enter__(self) -> TrialStore:
        return self

    def __exit__(self, *exception) -> None:
        self.close()

    def current_study(self) -> tuple[str, str] | None:
        """The current Study's (name, spec hash): the one recorded last; None before the first fit."""
        row = self.connection.execute(
            "SELECT study_name, spec_hash FROM studies ORDER BY rowid DESC LIMIT 1"
        ).fetchone()
        return None if row is None else (row["study_name"], row["spec_hash"])

    def study_names(self) -> set[str]:
        return {row["study_name"] for row in self.connection.execute("SELECT study_name FROM studies")}

    def add_study(self, study_name: str, spec_hash: str) -> None:
        """Record a Study; it becomes the current Study."""
        self.connection.execute(
            "INSERT INTO studies (study_name, spec_hash, created_at) VALUES (?, ?, ?)",
            (study_name, spec_hash, now()),
        )

    def resume_study(self, study_name: str, spec_hash: str) -> str:
        """The current Study's name, checked against spec_hash; a first Study called study_name if none yet."""
        current = self.current_study()
        if current is None:
            self.add_study(study_name, spec_hash)
            return study_name
        current_name, current_hash = current
        if current_hash != spec_hash:
            raise SpecMismatch(
                f"spec hash {spec_hash} differs from {current_hash}, which Study '{current_name}' was started "
                "with: Fit parameters, templates, render_glob, run command, run_vars or seed changed. "
                "Resume refused; restore the spec or start a new Study with fit --new-study."
            )
        return current_name

    def fit_token(self) -> FitToken:
        row = self.connection.execute("SELECT fit_token, created_at FROM fit WHERE id = 1").fetchone()
        return FitToken(row["fit_token"], row["created_at"])

    def next_trial_number(self) -> int:
        (highest,) = self.connection.execute("SELECT MAX(trial_number) FROM trials").fetchone()
        return 1 if highest is None else highest + 1

    def add_rendered(
        self,
        identity: TrialIdentity,
        *,
        study_name: str,
        seed: int,
        spec_hash: str,
        job_name: str,
        config_hash: str | None,
        model_version: str | None,
    ) -> int:
        cursor = self.connection.execute(
            """INSERT INTO trials (trial_number, optuna_trial_number, study_name, params, seed, state,
                   job_name, config_hash, spec_hash, model_version, retry_of, host, rendered_at)
               VALUES (?, ?, ?, ?, ?, 'rendered', ?, ?, ?, ?, ?, ?, ?)""",
            (
                identity.trial_number,
                identity.optuna_trial_number,
                study_name,
                json.dumps(identity.params),
                seed,
                job_name,
                config_hash,
                spec_hash,
                model_version,
                identity.retry_of,
                socket.gethostname(),
                now(),
            ),
        )
        return cursor.lastrowid

    def add_render_failed(
        self,
        identity: TrialIdentity,
        *,
        study_name: str,
        seed: int,
        spec_hash: str,
        job_name: str,
        failure_reason: str,
    ) -> int:
        """Record a Trial whose configs failed to render: a Model failure that never had a job."""
        with self.transaction():
            trial_id = self.add_rendered(
                identity,
                study_name=study_name,
                seed=seed,
                spec_hash=spec_hash,
                job_name=job_name,
                config_hash=None,
                model_version=None,
            )
            self.mark_failed(trial_id, "model", failure_reason)
        return trial_id

    def mark_submitted(self, trial_id: int, job_id: str) -> None:
        self.move(trial_id, "submitted", job_id=job_id, submitted_at=now())

    def mark_complete(self, trial_id: int, evaluator_id: str, loss: float, status: str, terms: Any) -> None:
        with self.transaction():
            self.add_score(trial_id, evaluator_id, loss, status, terms)
            self.move(trial_id, "complete", ended_at=now())

    def add_score(self, trial_id: int, evaluator_id: str, loss: float, status: str, terms: Any) -> None:
        """Record one evaluator's score of a Trial; a second score by the same evaluator is refused."""
        try:
            self.connection.execute(
                "INSERT INTO scores (trial_id, evaluator_id, loss, terms, status, scored_at) VALUES (?, ?, ?, ?, ?, ?)",
                (trial_id, evaluator_id, loss, json.dumps(terms), status, now()),
            )
        except sqlite3.IntegrityError as error:
            raise TrialStoreError(f"Trial {trial_id}: cannot score with evaluator {evaluator_id}: {error}") from error

    def mark_failed(self, trial_id: int, failure_class: str, failure_reason: str) -> None:
        self.move(trial_id, "failed", failure_class=failure_class, failure_reason=failure_reason, ended_at=now())

    def move(self, trial_id: int, new_state: str, **columns: Any) -> None:
        """Change a Trial's state, refusing any move that is not forward."""
        row = self.connection.execute("SELECT state FROM trials WHERE id = ?", (trial_id,)).fetchone()
        if row is None:
            raise TrialStoreError(f"no Trial with id {trial_id}")
        if new_state not in NEXT_STATES[row["state"]]:
            raise TrialStoreError(f"Trial {trial_id}: cannot move from {row['state']} to {new_state}")
        if new_state in ("complete", "failed", "cancelled"):
            columns["wall_time"] = self.wall_time(trial_id, columns.get("ended_at"))
        assignments = ", ".join(f"{column} = ?" for column in ["state", *columns])
        self.connection.execute(
            f"UPDATE trials SET {assignments} WHERE id = ?", (new_state, *columns.values(), trial_id)
        )

    def wall_time(self, trial_id: int, ended_at: str | None) -> float | None:
        (submitted_at,) = self.connection.execute(
            "SELECT submitted_at FROM trials WHERE id = ?", (trial_id,)
        ).fetchone()
        if submitted_at is None or ended_at is None:
            return None
        return (datetime.fromisoformat(ended_at) - datetime.fromisoformat(submitted_at)).total_seconds()

    @contextmanager
    def transaction(self) -> Iterator[None]:
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise
        self.connection.execute("COMMIT")

    def trials(self, study_name: str | None = None) -> list[TrialRecord]:
        """Every Trial, or only study_name's, in Trial number order."""
        rows = self.connection.execute(
            "SELECT * FROM trials WHERE ? IS NULL OR study_name = ? ORDER BY trial_number", (study_name, study_name)
        ).fetchall()
        return [to_record(row) for row in rows]

    def scored_by(self, evaluator_id: str) -> dict[int, float]:
        """Trial id to loss, for every Trial scored by evaluator_id."""
        rows = self.connection.execute("SELECT trial_id, loss FROM scores WHERE evaluator_id = ?", (evaluator_id,))
        return {row["trial_id"]: row["loss"] for row in rows}

    def scores(self) -> list[ScoreRecord]:
        rows = self.connection.execute(
            "SELECT trial_id, evaluator_id, loss, status, scored_at FROM scores ORDER BY rowid"
        ).fetchall()
        return [ScoreRecord(**dict(row)) for row in rows]

    def change_count(self) -> int:
        """Rows changed through this connection so far; it moves whenever the database does."""
        return self.connection.total_changes

    def trial(self, trial_id: int) -> TrialRecord:
        row = self.connection.execute("SELECT * FROM trials WHERE id = ?", (trial_id,)).fetchone()
        if row is None:
            raise TrialStoreError(f"no Trial with id {trial_id}")
        return to_record(row)

    def retry_chain(self, trial_id: int) -> list[TrialRecord]:
        """This Trial and the Trials it retries, following retry_of back to the original; oldest first.

        Raises TrialStoreError if the Trial, or any Trial its chain links to, is missing.
        """
        rows = self.connection.execute(
            """WITH RECURSIVE chain(id, depth) AS (
                   SELECT ?, 0
                   UNION ALL
                   SELECT trials.retry_of, chain.depth + 1 FROM trials JOIN chain ON trials.id = chain.id
                   WHERE trials.retry_of IS NOT NULL
               )
               SELECT chain.id AS chain_id, trials.* FROM chain LEFT JOIN trials ON trials.id = chain.id
               ORDER BY chain.depth DESC""",
            (trial_id,),
        ).fetchall()
        for row in rows:
            if row["id"] is None:
                raise TrialStoreError(f"no Trial with id {row['chain_id']}")
        return [to_record(row) for row in rows]

    def first_score(self, trial_id: int) -> ScoreRecord:
        """A complete Trial's first score: the one its fit recorded and told Optuna."""
        row = self.connection.execute(
            """SELECT trial_id, evaluator_id, loss, status, scored_at FROM scores
               WHERE trial_id = ? ORDER BY scored_at, rowid LIMIT 1""",
            (trial_id,),
        ).fetchone()
        if row is None:
            raise TrialStoreError(f"Trial {trial_id} has no score")
        return ScoreRecord(**dict(row))

    def told_loss(self, trial_id: int) -> float:
        """The loss the fit told Optuna for a complete Trial: its first score."""
        return self.first_score(trial_id).loss

    def unretried_failures(self, study_name: str | None = None) -> list[TrialRecord]:
        """Failed Trials with no Retry yet, every Study's or only study_name's, oldest ended_at first."""
        rows = self.connection.execute(
            """SELECT * FROM trials AS failed WHERE state = 'failed' AND (? IS NULL OR study_name = ?)
               AND NOT EXISTS (SELECT 1 FROM trials AS retry WHERE retry.retry_of = failed.id)
               ORDER BY ended_at, id""",
            (study_name, study_name),
        ).fetchall()
        return [to_record(row) for row in rows]

    def first_trial_number(self, study_name: str) -> int | None:
        """The Trial number of study_name's first Trial (its smoke run); None if it has none yet."""
        (first,) = self.connection.execute(
            "SELECT MIN(trial_number) FROM trials WHERE study_name = ?", (study_name,)
        ).fetchone()
        return first


# Failure classes stored under an older name, read as their current one.
RENAMED_FAILURE_CLASSES = {"timeout": "resource_limit"}


def to_record(row: sqlite3.Row) -> TrialRecord:
    return TrialRecord(
        id=row["id"],
        trial_number=row["trial_number"],
        optuna_trial_number=row["optuna_trial_number"],
        study_name=row["study_name"],
        params=json.loads(row["params"]),
        seed=row["seed"],
        state=row["state"],
        job_id=row["job_id"],
        job_name=row["job_name"],
        retry_of=row["retry_of"],
        failure_class=RENAMED_FAILURE_CLASSES.get(row["failure_class"], row["failure_class"]),
        failure_reason=row["failure_reason"],
        config_hash=row["config_hash"],
        spec_hash=row["spec_hash"],
        model_version=row["model_version"],
        rendered_at=row["rendered_at"],
        submitted_at=row["submitted_at"],
        ended_at=row["ended_at"],
    )
