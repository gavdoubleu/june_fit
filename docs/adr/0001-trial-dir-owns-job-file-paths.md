# The Trial dir, not the Backend, decides where a job's files go

A job's stdout, stderr and exit-codes file always live in its Trial dir, at paths the Trial dir chooses; `ExecutionBackend.submit` is handed them (`JobFiles`) and must honour them (SLURM via `sbatch -o/-e`). Logs then sit in the same place for every backend, `TrialEnd.log_files` and the first-Trial failure message are right without asking the backend, and a restarted fitter works the paths out again from the Trial dir alone, with no new column in the Trial database.

## Considered Options

- **Backend chooses, returns the paths** (from `submit`, or a `log_files(job_id)` method). Copes with a scheduler that will not take our paths, but the paths would have to be stored in the Trial database (schema change) or asked for on resume, which fails once SLURM has forgotten the job. Rejected.

## Consequences

- A future backend that cannot write to given paths must copy its logs into place itself; it may not move them.
- The backend still reads `exit_codes.json` (the job script ↔ backend contract), but at the path it was given, never one it builds.
