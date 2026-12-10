Golden SLURM output for the Layer 1 parsing tests (`tests/test_slurm_parsing.py`).

Files without a suffix were captured verbatim on NCC (SLURM 23.11.10, 2026-12-09) from small probe jobs on
partition `cpu`, qos `debug`: one that exits 0, one that exits 3, one past its 1-minute limit, one over `--mem=100M`,
one held then cancelled, one running an `srun` step, and two with the same name.

| File | Command |
|---|---|
| `sbatch_parsable.txt` | `sbatch --parsable ...` |
| `sbatch_errors_permanent.txt` | stderr of refused submits: bad partition (two lines, the first NCC's own), bad qos, `-t 03:00:00` on debug (two lines), missing script |
| `sacct_live.txt` | `sacct -X -n -P -j <ids> -o JobID,State,ExitCode,Reason -S <start>` while jobs ran (the held one PENDING) |
| `sacct_final.txt` | the same after every job ended (the held one cancelled by its user) |
| `sacct_with_steps.txt`, `sacct_with_steps_running.txt` | the same without `-X`, so steps are listed |
| `squeue_states.txt` | `squeue -h -u <user> -o %i\|%T` |
| `squeue_named_synthetic.txt` | `squeue -h -u <user> -o %i\|%T\|%j`, the form june-fit now uses (NCC had no jobs queued to capture; the format itself was checked there) |
| `sacct_by_name.txt` | `sacct -X -n -P --name=<name> -u <user> -o JobID,JobName,Submit -S <start>`: two jobs, one Submit second |

On NCC `sacct -X` gives `None` as the Reason of every job, whatever its state.

Files ending `_synthetic` are hand-written in the same format, for output that cannot be produced on demand:
states only a node failure, preemption, requeue or admin brings (`sacct_states_synthetic.txt`), job ids that
wrapped (`sacct_by_name_wrapped_synthetic.txt`), controller errors (`sbatch_errors_transient_synthetic.txt`), a
multi-cluster `--parsable` id (`sbatch_parsable_cluster_synthetic.txt`), squeue with job names
(`squeue_named_synthetic.txt`) and errors NCC did not give
(`sbatch_errors_permanent_synthetic.txt`).
