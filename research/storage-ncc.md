# SQLite/Optuna storage safety on NCC filesystem

Issue: #3. Question: is an SQLite file on NCC shared storage safe as the trial database and Optuna storage, with one writer (fitter on login node)? Which storage survives the fitter being killed and restarted?

## Context

- Fitter: one long-running process on a head node (tmux). Compute jobs write only `result.json` into trial dirs; they never touch the DB (`idea.md`, Execution layer, Filesystem).
- So DB access is single process, single host at a time. That is the key fact.

## 1. What filesystem is NCC home/project storage?

- NCC public docs do **not** name the filesystem type (NFS/Lustre/GPFS/Ceph). They say: new accounts on `/home3` with 250 GB quota; group dirs under `/projects`; "The file store is not backed up"; head nodes and storage on UPS, some compute nodes not. [NCC guide][ncc]
- Shared between head and compute nodes (per `idea.md`), so it is a network filesystem of some kind. Exact type and mount options (`lock`/`nolock`, NFS version) unverified. Check on the cluster:
  ```
  findmnt -T "$HOME" -o TARGET,SOURCE,FSTYPE,OPTIONS
  findmnt -T /projects -o TARGET,SOURCE,FSTYPE,OPTIONS
  ```
- Two head nodes exist: `ncc1.clients.dur.ac.uk` (new) and `ncc.clients.dur.ac.uk` (old). [NCC guide][ncc] Risk: fitter accidentally started on both.
- Head-node policy: "Any jobs found to be running on a headnode may be terminated without warning." [NCC guide][ncc] So the fitter must assume it can be killed at any time (SIGKILL, no clean shutdown). Keep it lightweight (it only polls Slurm) and make restart routine.

## 2. SQLite on a network filesystem

Primary-source position:
- Locking is the danger: "POSIX advisory locking is known to be buggy or even unimplemented on many NFS implementations … Your best defense is to not use SQLite for files on a network filesystem." [SQLite locking][lock]
- Corruption arises "if two or more threads or processes try to access the same database at the same time" on buggy locks. [How to corrupt §2.1][corrupt] I.e. the failure needs **concurrent** access.
- SQLite's own list of acceptable options includes "one at a time, exclusive access". [SQLite over network][net] Generic sync caveat: network fsync "can be less robust than local filesystem sync" and writes may land out of order; "Rely upon it at your … peril". [SQLite over network][net]
- Application crash/kill mid-transaction is safe: partial transaction "automatically rolled back the next time the database file is accessed", provided journal is not OFF/MEMORY and the `-journal`/`-wal` file is kept with the DB. [How to corrupt][corrupt]

WAL specifically:
- "WAL does not work over a network filesystem" because it needs shared memory (`-shm`, mmapped) across all users of the DB. [WAL §1, §2.2][wal]
- Exception: `PRAGMA locking_mode=EXCLUSIVE` set before first WAL access means no `-shm` is ever created. [WAL §8][wal]
- WAL needs fewer fsyncs; sync failure only corrupts during checkpoint. [WAL §1][wal], [How to corrupt §3.1][corrupt]
- Gain of WAL is reader/writer concurrency, which a single-process fitter does not need.

Verdict: SQLite on NCC shared storage is acceptable **only** with exactly one process ever opening it. Use default rollback journal (`journal_mode=DELETE`), `synchronous=FULL` (SQLite's recommended setting for robustness [How to corrupt §3.2][corrupt]), and `locking_mode=EXCLUSIVE`. No WAL benefit here; WAL without EXCLUSIVE is unsupported on network FS.

## 3. Optuna storage options

- **RDBStorage + SQLite**: Optuna: "We would never recommend SQLite3 for parallel optimization." [RDBStorage][rdb] Fine for a single process, but inherits all SQLite-on-NFS caveats above, and Optuna (SQLAlchemy) opens its own connection, so it cannot share an `EXCLUSIVE` file with the frame's trial DB. Separate files needed.
- **Heartbeat** (auto-fail of dead RUNNING trials) is experimental and "will not work" with `ask()`/`tell()`. [RDBStorage][rdb] Fitter uses ask/tell, so heartbeat is irrelevant for either backend.
- **JournalStorage + JournalFileBackend**: append-only log of operations; on restart "the storage can re-establish the contents in memory by replaying the operations". [JournalStorage][journal] Optuna explicitly offers it because "SQLite3 might not work on NFS … since fcntl() file locking is broken on many NFS implementations". [JournalFileBackend][jfb]
  - Locks avoid fcntl: `JournalFileOpenLock` (O_EXCL create; NFSv3+, kernel ≥2.6) or `JournalFileSymlinkLock` (default, any NFS). Stale lock force-released after `grace_period` (default 30 s), so a SIGKILL mid-append does not deadlock restart. [source: `_file.py`][src]
  - Each append is `write` + `flush` + `os.fsync`. Reader tolerates a torn final line (no trailing newline) by skipping it; a torn line followed by later lines raises `ValueError`. [source][src] Kill mid-append is therefore recoverable but worth a startup check (truncate a trailing partial line before reopening).
  - "doesn't support a high level of write concurrency" [JournalFileBackend][jfb]: irrelevant at ~20 trials/day.
- **Restart with ask/tell**: `Study.tell` accepts "A Trial object or a trial number" [Study][study], so a restarted fitter can `load_study` and `tell(trial_number, value)` for trials that were RUNNING when it died, using its own job-ID record. Works with both backends.

## 4. What survives kill and restart

| Option | Survives SIGKILL of fitter | NFS lock dependence | Notes |
|---|---|---|---|
| SQLite rollback journal, `synchronous=FULL` | Yes (hot journal rollback) | fcntl, but harmless if truly single process | Keep `-journal` beside DB; never copy DB alone |
| SQLite WAL (shared mode) | n/a | Unsupported on network FS | Avoid |
| SQLite WAL + `locking_mode=EXCLUSIVE` | Yes | fcntl | No benefit over rollback for one process |
| Optuna JournalFileBackend + OpenLock/SymlinkLock | Yes (log replay; stale lock auto-released) | None (O_EXCL / symlink) | Optuna's documented NFS path |
| Server DB (Postgres/MySQL) | Yes | None | No server available on NCC; overkill |

Not backed up [NCC guide][ncc]: all options need periodic off-system copies (e.g. `sqlite3 trials.db ".backup …"` and copying the journal file) from within the fitter.

## Recommendation

1. **Optuna**: `JournalStorage(JournalFileBackend(path, lock_obj=JournalFileOpenLock(path)))` on shared storage (fall back to `JournalFileSymlinkLock` if `findmnt` shows NFS < v3). No fcntl dependence; replay-on-restart.
2. **Frame trial DB** (source of truth: params, job IDs, status, hashes): separate SQLite file, `journal_mode=DELETE`, `synchronous=FULL`, `locking_mode=EXCLUSIVE`. Not WAL.
3. **Enforce single fitter** across both head nodes with an app-level lockfile created with `O_CREAT|O_EXCL` holding `host:pid:start_time`; refuse to start if present unless stale (pid absent on recorded host). This, not the filesystem, is what makes SQLite safe here.
4. **Restart path**: load both stores; for each Optuna trial still RUNNING, look up job ID in trial DB → `squeue`/`sacct` → resume polling, or `tell(trial_number, …)` with result/FAIL. Do not rely on Optuna heartbeat.
5. Run `findmnt` once on NCC to confirm FS type and NFS version; record it in `fit.yaml` docs.

Unresolved: actual FS type/mount options of `/home3` and `/projects` (not in public docs; check with `findmnt` or ask ncc.admin).

[ncc]: https://ncc1.clients.dur.ac.uk/
[net]: https://www.sqlite.org/useovernet.html
[wal]: https://www.sqlite.org/wal.html
[lock]: https://www.sqlite.org/lockingv3.html
[corrupt]: https://www.sqlite.org/howtocorrupt.html
[rdb]: https://optuna.readthedocs.io/en/stable/reference/generated/optuna.storages.RDBStorage.html
[journal]: https://optuna.readthedocs.io/en/stable/reference/generated/optuna.storages.JournalStorage.html
[jfb]: https://optuna.readthedocs.io/en/stable/reference/generated/optuna.storages.journal.JournalFileBackend.html
[src]: https://github.com/optuna/optuna/blob/master/optuna/storages/journal/_file.py
[study]: https://optuna.readthedocs.io/en/stable/reference/generated/optuna.study.Study.html
