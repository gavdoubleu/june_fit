# Goals for v2

Ideas deliberately left out of v1, kept here so they are not lost. Each says where it came from.

## SLURM execution layer

- **Adaptive resource requests.** Adjust `execution.slurm.time` (and possibly `mem`) from the run times and peak memory of finished Trials (`sacct` Elapsed / MaxRSS), so the fit stops asking SLURM for far more than it needs. Always err on the side of the job finishing: a long Trial killed because `time` was a little short costs far more than an over-generous request. Any shrink must keep a wide safety margin over the slowest Trial seen so far, and never go below what a Resource-limit failure has shown is needed. (From the grilling for [Write PRD: SLURM execution layer](https://github.com/gavdoubleu/june_fit/issues/12).)
- **Choosing `ntasks` by benchmarking.** A crude background benchmark to pick `ntasks` per Trial, trading speed against memory: too few ranks is slow, too many can overload memory. The same rule applies: prefer settings that finish. (Same source.)
- **Launcher for the fitter as a SLURM job.** A helper (e.g. `june-fit fit --sbatch`) or a documented `fitter.sh` that runs the fitter itself as a `long-cpu` job, with its `-t` covering `max_hours` plus the time to drain running Trials. (Same source; see also [Ask NCC admins about a login-node fitter](https://github.com/gavdoubleu/june_fit/issues/33).)

## Loss and Shares

- **Grounding Shares in effective information.** v1 sets each **Data source**'s **Share** by hand. Read as a weighted composite (power) likelihood, a Share says how much independent information the source carries: weight = effective number of independent observations / nominal count. Correlated points (e.g. many Priest deaths at one settlement) push the effective count well below the nominal one. Possible ways to estimate it:
  - **Overdispersed likelihoods inside a source**: negative binomial or Dirichlet-multinomial in place of Poisson or multinomial, which estimate an effective sample size in the model itself (Thorson et al. 2017).
  - **Francis-style iterative reweighting**: read each source's effective N from its residuals at the best fit, reset the Shares, and **rescore** the existing **Trials** with the new **Evaluator**, so no new simulations are needed (Francis 2011, *Can. J. Fish. Aquat. Sci.* 68:1124–1138).
  - **Curvature or magnitude adjustment** of the combined likelihood, if posteriors or uncertainty are wanted, not only the optimum (Ribatet et al. 2012; Pauli et al. 2011).
  - **Synthetic likelihood** across all sources, with covariance from seed repeats per point. It handles correlation between sources too, but needs many repeats per Trial (Wood 2010).

  (From the grilling for [Plague cost method: port the conformal p-value cost or redesign](https://github.com/gavdoubleu/june_fit/issues/41).)
