# NCC (Durham) SLURM facts for the execution layer

Answers issue #4. Researched 2026-12-04.

**Legend:** **[doc]** = stated in official NCC docs. **[local]** = local notes or admin email. **[slurm]** = upstream SLURM docs. **[UNVERIFIED]** = inferred or absent from docs; check on the cluster.

## Sources

- S1: NCC docs home, https://nccadmin.webspace.durham.ac.uk/
- S2: NCC cheatsheet, https://ncc1.clients.dur.ac.uk/cheatsheet/ (mirror: https://nccadmin.webspace.durham.ac.uk/cheatsheet/)
- S3: NCC preemption page, https://nccadmin.webspace.durham.ac.uk/preemption/
- S4: `my_june/ncc_documentation.md` (NCC admin reply, saved locally)
- S5: SLURM `sacct` man page, https://slurm.schedmd.com/sacct.html
- S6: uv install docs, https://docs.astral.sh/uv/getting-started/installation/
- S7: `JUNE2/README.md`, `JUNE2/USER_GUIDE.md` (`mpirun -n N ./build/disease_sim ...`)

## Headline risks for `idea.md`

1. **Login-node fitter may breach policy.** S1: "all activity must be through SLURM"; accounts that run code outside SLURM "will be blocked". A long-lived tmux process on the head node is not explicitly covered, but is at risk. **[UNVERIFIED]**: ask NCC admins whether a light, mostly-sleeping orchestrator (submit/poll loop) is acceptable. Fallback: run the fitter itself as a `long-cpu` job (1 core, up to 14 days) that submits child jobs, if sbatch from compute nodes is allowed **[UNVERIFIED]**.
2. **No supported MPI.** S4 (admin): "no up to date MPI support on NCC"; NCC is for single-GPU/single-node work and multi-node jobs are not supported. S1 says the `cpu` partition "can span multiple nodes", which contradicts that; treat multi-node as unsupported. JUNE2 needs `mpirun` (S7), so the trial script must use an MPI that works on one node. **[UNVERIFIED]**: whether any `openmpi`/`mpich` module exists (`module avail`), or whether a user-built MPI is needed. The local log `my_june/log_1.0_967484.log` shows a 32-rank run with what looks like a SLURM job ID, so a working route may already exist. Confirm where it ran and how MPI was supplied.

## Answers

### Long-running process on the login node
- Not explicitly addressed. "All activity must be through SLURM", and non-SLURM use leads to blocking **[doc S1]**. Interactive shells should be closed when finished **[doc S1]**. See risk 1. **[UNVERIFIED]**
- Head nodes: `ncc1.clients.dur.ac.uk` (new) and `ncc.clients.dur.ac.uk` (old, research students and staff only) **[doc S1]**. The head-node OS is too old for Python 3.13 **[local S4]**.

### `sacct` / `squeue` and state strings
- `squeue [-u user] [-l]`, `scontrol show job`, `scancel`, `sinfo` are documented **[doc S2]**. `sacct -l` and `sstat <jobid>.batch` are documented **[doc S1]**, so accounting is enabled.
- The NCC docs list only the short codes PD, R, CG and CA **[doc S1]**.
- Full `sacct` state set **[slurm S5]**: `BOOT_FAIL, CANCELLED, COMPLETED, DEADLINE, FAILED, NODE_FAIL, OUT_OF_MEMORY, PENDING, PREEMPTED, RUNNING, REQUEUED, RESIZING, REVOKED, SUSPENDED, TIMEOUT`. `squeue` also shows `COMPLETING`. A `+` suffix may follow a state, e.g. `CANCELLED by <uid>`, so parse the first token.
- Suggested poll: `sacct -X -n -P -j <ids> -o JobID,State,ExitCode` (all flags valid per S5). Treat `COMPLETED` together with a present `result.json` as success. Treat any other terminal state as a failed trial. Treat `PENDING/RUNNING/REQUEUED/SUSPENDED/COMPLETING` as live.
- **[UNVERIFIED]**: the SLURM version, and how long a job stays visible to `squeue` after it ends (it drops out quickly, so use `sacct` for terminal state).

### Partitions, limits and GPU/CPU split **[doc S1, S2]**
| Partition | Access | Resources / per-job limits |
|---|---|---|
| `cpu` | everyone | No GPUs. Pool of 134 cores. Max 32 cores and 60G per node |
| `ug-gpu-small` / `tpg-gpu-small` | UG / taught PG | 52 GPUs. 1 GPU, ≤4 CPU, ≤28G |
| `res-gpu-small` | research PG and staff | 64 GPUs. 1 GPU, ≤4 CPU, ≤28G |
| `res-gpu-large` | research PG and staff | 4 GPUs. ≤16 CPU |
| `gpu-bigmem` | on request | 8 GPUs. ≤8 CPU, ≤56G |

- Default per job: 1 CPU, 2G per CPU, **30 min walltime**. Always set `-t`, `-c`/`-n` and `--mem`.
- QoS (max walltime): `debug` 2 h, `short` 2 d, `long-high-prio` 7 d (≤4 jobs per user), `long-low-prio` 7 d (≤5 jobs per user, preemptible), `long-cpu` 14 d (`cpu` partition only).
- GPU cap: 4 GPUs per user in total, 1 per job. This "may change without notice".
- Preemption **[doc S3]**: `long-low-prio` jobs get SIGTERM, then are killed 2 min later. They are requeued only with `#SBATCH --requeue`. The fitter should avoid `long-low-prio`, or treat `PREEMPTED`/`REQUEUED` as non-terminal.
- JUNE2 trials are CPU/MPI work, so use partition `cpu` with QoS `short` (≤2 d) or `long-cpu`. A single-node job is capped at 32 ranks.
- **[UNVERIFIED]**: per-user caps for `short`/`long-cpu`/`cpu`. The docs list none, but `sacctmgr show qos` may show `MaxJobsPU`/`MaxTRESPU`. The 134-core pool also bounds how many trials can run at once. Check the exact `--qos` names with `sacctmgr show qos format=name,maxwall,maxjobspu`.

### `mpirun` under sbatch and modules
- JUNE2 invocation: `mpirun -n <ranks> ./build/disease_sim --world <h5> --config <yaml>` **[local S7]**.
- Batch scripts need `source /etc/profile` before `module` **[doc S1, S2]**. List modules with `module avail`.
- GCC 10–15 are available as modules. CMake and hdf5-cpp are available everywhere **[local S4]**.
- MPI: no up-to-date MPI support **[local S4]**. Suggested sbatch shape, **[UNVERIFIED]**: `#SBATCH -p cpu --qos=short -N 1 --ntasks=<ranks≤32> --mem=<≤60G> -t <limit>`, then `source /etc/profile; module load <gcc> <mpi?>; mpirun -n $SLURM_NTASKS ...`. Also unverified: whether `srun --mpi=pmix` works, and whether 60G is enough memory for the 65M-person England world.

### `uv`
- Not mentioned in the NCC docs. NCC expects users to create `venv`/`virtualenv` environments in `$HOME` **[doc S2, local S4]**.
- uv installs without root: `curl -LsSf https://astral.sh/uv/install.sh | sh` installs to `~/.local/bin`. `pip install uv` into a venv also works **[S6]**.
- **[UNVERIFIED]**: whether compute nodes and the head node can reach the internet; the glibc on the old head-node OS (Ubuntu 18.04/20.04 per S1, which is inconsistent); and whether a uv-managed Python 3.13 runs on the head node.
- Python: system Python up to 3.12 on all nodes. 3.13 is only on cpu7–10 and gpu13 **[local S4]**. Pin the fitter to ≤3.12, or pin jobs with `--nodelist`/constraint.

### Filesystems
- Home: `/home3/<user>` (accounts from Aug 2023 on, 250 GB quota) or `/home2` (older accounts, 100 GB). Check usage with `quota` **[doc S1, S2]**. No backups: "NCC is not a storage system" **[doc S1]**.
- Moving from `/home2` to `/home3` breaks venvs **[doc S1]**.
- Trial root: under `$HOME` (e.g. `/home3/<user>/june_fit_trials`) is the only shared path the docs name. **[UNVERIFIED]**: that `$HOME` is mounted on all compute nodes (very likely), and whether any scratch filesystem exists. Mind the quota: JUNE2 HDF5 event logs are large, so the evaluator should prune them after scoring.
- `/tmp` on compute nodes: not documented. **[UNVERIFIED]**. Assume it is node-local and not shared, as `idea.md` already does. Check with `srun -p cpu df -h /tmp $HOME`.

## On-cluster checklist
1. Ask admins whether a tmux orchestrator on `ncc1` is allowed, and whether `sbatch` works from compute nodes.
2. `module avail 2>&1 | grep -i mpi`. Find out how `log_1.0_967484.log` got MPI.
3. `sacctmgr show qos format=name,maxwall,maxjobspu,maxtrespu`; `sinfo -s`; `scontrol show partition cpu`.
4. `sinfo --version`; test `sacct -X -n -P -o JobID,State,ExitCode`.
5. `srun -p cpu -t 5 bash -c 'df -h /tmp $HOME; curl -sI https://astral.sh'`.
6. Install uv to `~/.local/bin` on the head node. Check that `uv run` works there and on cpu nodes.
