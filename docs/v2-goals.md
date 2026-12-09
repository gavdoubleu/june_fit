# Goals for v2

Ideas deliberately left out of v1, kept here so they are not lost. Each says where it came from.

## SLURM execution layer

- **Adaptive resource requests.** Adjust `execution.slurm.time` (and possibly `mem`) from the run times and peak memory of finished Trials (`sacct` Elapsed / MaxRSS), so the fit stops asking SLURM for far more than it needs. Always err on the side of the job finishing: a long Trial killed because `time` was a little short costs far more than an over-generous request. Any shrink must keep a wide safety margin over the slowest Trial seen so far, and never go below what a Resource-limit failure has shown is needed. (From the grilling for [Write PRD: SLURM execution layer](https://github.com/gavdoubleu/june_fit/issues/12).)
- **Choosing `ntasks` by benchmarking.** A crude background benchmark to pick `ntasks` per Trial, trading speed against memory: too few ranks is slow, too many can overload memory. The same rule applies: prefer settings that finish. (Same source.)
- **Launcher for the fitter as a SLURM job.** A helper (e.g. `june-fit fit --sbatch`) or a documented `fitter.sh` that runs the fitter itself as a `long-cpu` job, with its `-t` covering `max_hours` plus the time to drain running Trials. (Same source; see also [Ask NCC admins about a login-node fitter](https://github.com/gavdoubleu/june_fit/issues/33).)
