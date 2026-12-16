# Plague rat-coupled run on NCC

For [Set up the rat-coupled plague run on NCC](https://github.com/gavdoubleu/june_fit/issues/66). Done 2026-12-13: runs under sbatch; month 1 lands near the laptop; the Evaluator runs too.

## What is on NCC

`~` = `/home3/klcn31`.

| Item | Path | Pin / sha256 |
|---|---|---|
| JUNE2 `disease_sim` | `~/Work/JUNE2/JUNE2/build/disease_sim` | `a5fe82d` (`fork-main`), local CMake patch for yaml-cpp 0.6 (uncommitted); system HDF5 1.10 (`.so.103`), `~/.local` yaml-cpp 0.6.3, OpenMPI |
| Rats plugin | `~/Work/Rats/Rats/Simulation/cpp/build-round-down/libplague_rats_june_plugin.so` | Rats `plugin-round-down` `8ee6d75` (= `a6aa897` + 1e-30 stepper edit); `6f6e927f…8781` |
| World | `~/Work/MAY/MAY/output/Medieval_lay_subsidies/world_state_medieval_with_fairs_full.h5` | `77d6ad23…e2e2` (13 Dec) |
| Calendar CSVs | beside the world | `calendar_events.csv` `5b1aad35…1229`, catchment rules `84b5e4aa…f095` (= laptop) |
| Rat graph / initial state | `~/Work/JUNE2/JUNE2/data/data_plague/{rat_network,initial_state}_sparse_lay_subsidies*.h5` | as [rat-network README](../../data/rat-network/README.md) |
| Domain decomposition | `~/Work/JUNE2/JUNE2/data/domain_decomposition/plague` | |
| june_fit | `~/Work/JUNE2/june_fit/june_fit` (branch `plague`), venv `.venv` | `pip install -e .` for h5py |

## Build steps

- `disease_sim`: `~/Work/JUNE2/JUNE2/my_rebuild.sh` (re-runs itself on a compute node via `srun`; the login node has no MPI).
- Rats plugin, on a compute node:
  ```bash
  cd ~/Work/Rats/Rats && git checkout -B plugin-round-down origin/plugin-round-down
  cd Simulation/cpp && srun -p cpu -n 1 -c 8 -t 00:20:00 bash -c \
    'mkdir -p build-round-down && cd build-round-down &&
     cmake .. -DCMAKE_BUILD_TYPE=Release -DJUNE2_INCLUDE_DIR=$HOME/Work/JUNE2/JUNE2/include &&
     make -j8 plague_rats_june_plugin'
  ```
  It finds yaml-cpp in `~/yaml-cpp/build`; same file as `disease_sim`'s `~/.local` copy (sha256 equal). The old `build/` plugin (`376752e`, no round-down) is left in place, unused.

## Run

`fit.yaml` here: `../../fit.yaml` with NCC `run_vars` and respiratory initial 0.05 (the laptop smoke value, for comparison). Hand runs only. `run_smoke.sbatch <run_id> <seed> <end_date>` renders `../../templates` with it (`june-fit render`), cuts `end_date`, sets the rats seed, runs `disease_sim` serially under `/usr/bin/time -v` into `~/Work/plague_ncc_smoke/<run_id>/` (rats output in `rats/` there).

```bash
cd ~/Work/JUNE2/june_fit/june_fit/projects/plague/smoke/ncc
sbatch -p cpu -c 8 --mem 16G -t 01:00:00 run_smoke.sbatch month1_seed1348 1348 1348-07-01
```

## Results

Seed 1348, `OMP_NUM_THREADS=8`, one job per node (cpu7).

| | laptop month 1 (12 Dec world) | NCC month 1 (13 Dec world) |
|---|---|---|
| exit | 0 | 0 |
| wall | 14 m | 15 m |
| peak RSS | 7.9 GB | 8.0 GB |
| `simulation_events.h5` | 114 MB | 120 MB |
| rats `state.bin` | 1.25 GB | 1.25 GB |
| infections (incl. 100 seeds) | 1,534 | 1,576 |
| deaths | 775 | 809 |
| respiratory / animal bite / rat flea | 1,024 / 314 / 96 | 997 / 370 / 109 |
| settlements with a death | 103 | 106 |
| northmost death | lat 54.66 | lat 54.66 |

- Log: `[plague_rats] round-down: on, 7 compartments, threshold 0.50`.
- Within 2–4 % of the laptop; the world differs (13 Dec lodging fallback), so not expected to match exactly.
- Evaluator (`fit.yaml` evaluate flags) on the month-1 output: exit 0, 25 s, 0.14 GB on the login node. Loss meaningless for one month.

Full window not measured on NCC: a run (`full_seed1348`, job 1224954) was cancelled by the user after 4.5 min. Per-Trial cost stays the laptop figure (about 3.7 h, 8 GB) until the first fit measures it; month 1 here runs at laptop speed.

## Constraints for the fit

- **Nodes:** of 9 `cpu` nodes, only 2 (cpu7, cpu10; 128 cores, 773 GB each) were up on 13 Dec; the rest drained. Memory allows ~90 Trials per node; cores allow ~16 at 8 cores.
- **Disk:** `/home3` is NFS with transparent compression: the month-1 run dir takes 67 MB on disk for 1.37 GB apparent. Quota 250 GB, 135 GB used.
