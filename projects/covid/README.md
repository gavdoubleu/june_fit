# COVID fit: GB 2020 first wave

Fits JUNE2 to the 2020 GB first wave, against Regional deaths (#77). Terms are in [CONTEXT.md](CONTEXT.md).

Status, 2026-12-18: the check Trial passed, and the first Fit (`fit.yaml`) was launched at 13:17 (see "The Fit" below).

## Files

| Path | What |
|---|---|
| `templates/` | JUNE2 configs for 2020-02-01 → 2020-07-31: policy timeline, Ignitions, disease, contacts. The future Fit renders them per Trial |
| `templates/infection_outcome_rates_covid19.csv` | Outcome rates rebuilt from evidence. Read by `disease.yaml` from its own directory |
| `templates/contact_matrices.yaml` | JUNE1's contacts with every beta 1.0; transmission is scaled by Infectiousness. Written by `scripts/build_contact_matrices.py --unit-beta` |
| `fit_second.yaml`, `fit_second_check.yaml` | The second Fit (Study `covid_2020_second`) and its one-Trial check (see "Step 4" below for the values and limits) |
| `templates_second/` | The second Fit's templates (`plans/covid-second-fit.md`), in progress. Against `templates/`: weekday 09:00-17:00 is split at 13:00, `contact_matrices.yaml` takes the Fit parameters `non_residential_factor` and `grocery_beta`, Friend and Family visits are added (measured on target, see "Step 2" below; care home residents stop being guests on Friend visits on 15 May), and weekends fall on their real dates (in `templates/` every run starts on a Monday). Visits fall in lockdown and June (see "Step 3" below). Needs the world with the `relatives` network |
| `contact_matrices_june1.yaml` | Reference copy, not loaded: the same contacts with JUNE1's betas, i.e. the matrices trying to mimic JUNE1. Written by `scripts/build_contact_matrices.py` |
| `scripts/build_contact_matrices.py` | The JUNE1 parameters (beta, tau, alpha, C, p per venue) all three matrix files are written from; `--fit-betas` writes the one in `templates_second/` |
| `scripts/visit_rates.py` | Share of people in Household visits per day: `estimate` finds hosting rates that meet the survey targets, `measure` reads a run's encounter log. Needs the arrays `scripts/extract_visit_world.py` writes from the world (on Hamilton: `/nobackup/klcn31/covid_fit_check/visits/world`) |
| `scripts/build_relatives.py` | The `relatives` network for Family visits: `link` invents it, `write` adds it to a copy of the world (see "Step 2" below) |
| `evaluate.py` | The Evaluator: scores one run's daily deaths per Region against the Targets (see "Evaluator" below) |
| `data/regional-death-targets.csv` | The Targets: daily deaths per Region, 2020-03-01 → 2020-06-30. Provenance in `data/regional-death-targets-provenance.json`. Written by `data/build_targets.py ~/Work/my_june` |
| `data/region-codes.csv` | Region code → Region name and level-0 geo unit id. Written by `data/build_region_lookup.py` |
| `data/region-lookup.npz` | Gitignored symlink to the per-person Region lookup on `/nobackup` (see "External inputs"). Rebuild with `data/build_region_lookup.py WORLD_H5` |
| `tests/` | Evaluator and builder tests on small synthetic worlds: `PYTHONPATH=src python -m pytest projects/covid/tests` |

## Source: my_june

The templates are a snapshot of `configs/config_2020_covid/` from [gavdoubleu/my_june](https://github.com/gavdoubleu/my_june), branch `covid-2020-policy-timeline` at `1b2a72b`. On Hamilton it is cloned at `~/Work/my_june`.

Everything the configs were derived from stays in my_june and isn't copied here. Edit it there, then copy the change across:

- Policy timeline: `docs/covid_uk_policy_timeline.txt` → `policies.yaml`. Nation handling: `docs/adr/0001`. What can't be expressed: `docs/inexpressible_measures.md`
- Ignitions: `scripts/build_ignition_schedule.py`, `data/ignition_schedule.csv`, `docs/prd-february-2020-seeding-schedule.md` → `infection_seeds.yaml`
- Outcome rates: `scripts/build_outcome_rates.py`, `data/infection_outcome_rates_evidence/` → `data/data/infection_outcome_rates_covid19.csv`
- Regional away-from-work rates: `scripts/build_regional_adherence_evidence.py`, `data/regional_adherence_evidence/`
- Case and death timeline (a candidate Target source): `docs/covid_uk_case_numbers_timeline.txt`, `data/infection_seeds_evidence/`
- Glossary (Nation, XLGU, Measure, Policy, Ignition): my_june `CONTEXT.md`

Changes from the snapshot:

- `simulation.yaml`: config paths are `{{ config_dir }}/…`, as in plague. Slim event output: only `deaths` and `hospital_admissions` are recorded, with no lookups: no people lookup or properties, activities, venue lookup, population summary or networks (the last two are ~1.4 GB on gb_2020). The Evaluator takes Regions from `data/region-lookup.npz`. my_june keeps every type, because its validation panels also read `events/symptom_changes`. The core-scaling smoke runs of 2026-12-17 used the templates from before this change, so they record every type (an 11.8 GB events file at n16)
- `simulation.yaml`: the run starts at `{{ '2020-02-06' | shift_days(ignition_offset) }}`, two days before the earliest Ignition, and ends 2020-06-30 for every Trial (my_june: 2020-02-01 → 2020-07-31). Checkpoints are off
- `infection_seeds.yaml`: each Ignition `date:` is `{{ '<snapshot date>' | shift_days(ignition_offset) }}`, so my_june's `check` no longer applies to this copy
- `disease.yaml`: the `max_infectiousness` lognormal's `scale` (median) is `{{ infectiousness }}`, not 1
- `policies.yaml`: only the header, which described my_june's run window
- `parallel.yaml`: MGU decomposition files are `{{ domain_decomposition_dir }}/…`. `save_partition` is off, because its `output/partition.json` is relative to the working directory and every Trial would write the same file
- `disease.yaml`: the outcome-rates CSV is next to it, not at `../../data/data/`
- Not copied: `contact_matrices_new.yaml` (not loaded) and `simulation_multi.yaml` (points at `config_2021`)
- `contact_matrices.yaml`: no longer from my_june; written by `scripts/build_contact_matrices.py` (#84). Against my_june's copy: hospital bins are the world's `[worker, patient]`; care home is JUNE1's matrix with a visitor bin (my_june's had its physical off-diagonals transposed); household, classroom and university groups are JUNE1's betas and contacts (my_june's household entries were shifted, and its betas 3-4x JUNE1's); the company, school and university parent matrices carry JUNE1's between-office (10% of 4.8), cross-year (xi = 0.3) and cross-year university contacts. Contacts are per hour and unweighted; JUNE1's alpha = 2 is the physical_contact mode multiplier in `disease.yaml` (the Close-contact factor), and in the template every beta is 1.0

## Evaluator

`evaluate.py` scores one run dir (one run per Trial, #80) with core `poisson_deviance` per Region over the Scoring window, combined by core `combine` with design-effect Shares (#77, #78, #88). Its docstring says what it reads and when it refuses a run. There is no Cleanup: it reads `/events/deaths` straight from `simulation_events.h5` (add one only if the check Trial leaves over ~1 GB).

The decided evaluate command, for `fit.yaml`:

```yaml
evaluate: >-
  {evaluator_python} evaluate.py --trial-dir {trial_dir} --data {data_dir} --out {result_path} --run-id run
  --window-start 2020-03-01 --window-end 2020-06-30
  --design-effect-rho 0.02 --cluster-population 180000 --expected-count-floor 1.0
```

World guard: the lookup stores the world's fingerprint (root attributes `creation_timestamp`, `num_people`, `num_geo_units`, `MAY_version`). Each run's world is opened at the manifest's `lineage.world_path`, which must be absolute, and only those attributes are read. So a Rescore needs the world to still be at the path the run recorded.

## External inputs (Hamilton)

| Input | Path |
|---|---|
| World | `/nobackup/klcn31/covid_fit/gb_2020/world_state_gb_2020.h5` (24 GB, built 2026-12-04; `build_profile.json` beside it) |
| World archive | `/nobackup/klcn31/covid_fit/world_download/gb_2020_world_state.tar.zst`, from https://www.ippp.dur.ac.uk/~gwoolman/ (fetched 2026-12-16) |
| World-builder input | `/nobackup/klcn31/covid_fit/data_2020/`, from the same page's `data_2020/data_2020.tar.gz`. Not used by a run |
| Domain decomposition | `~/Work/JUNE/JUNE2/data/domain_decomposition/2021/`, identical to my_june's `data/data/domain_decomposition/2021/` |
| Region lookup | `/nobackup/klcn31/covid_fit/gb_2020/region-lookup.npz`, from `data/build_region_lookup.py`; records the world's path, sha256 and fingerprint |
| disease_sim | `~/Work/JUNE/JUNE2/build/disease_sim`, the plague build (see `../plague/hamilton/README.md`). Not yet run on these configs |

World sha256: `ad9ff83ca2fe39a064e8ab777056a851d37dc2c307afe1e7e854740bb5991586`

## The Fit

`fit.yaml` (Study `covid_2020_first`) and its one-Trial check `fit_check.yaml` are written to `plans/covid-first-fit.md`, which records every decision and links the ticket behind it. The plan's Phases 4 (check Trial) and 5 (launch) say how to run them. Still a stopgap: the Ignitions are `exact`, not clustered (`infection_seeds.yaml` header).

### Check Trial (2026-12-18, SLURM job 19777435)

One Trial of `fit_check.yaml` at the initial values (Infectiousness 0.42, Ignition offset 0). It passed: Render → Run → Evaluate end to end, the run ended 2020-06-30, no checkpoints, deaths in all 11 Regions, loss 35026.1.

| Measurement | Value |
|---|---|
| Wall time | 1 h 43 min 54 s, 16 ranks |
| Per simulated day | ~43 s (wall time / 146 days, so including startup and merge) |
| Merge time | Not measured: `job.out` has no timestamps |
| MaxRSS | 109158048K (~104 GiB), of `mem: 128G` |
| Disk | 3.2 MB for the whole trial root, so no Cleanup |
| Queue wait | ~12 h 47 min |

`time` was then lowered from 4 h to 3 h. The plan suggests 1.5 × the wall time (~2 h 36 min); the extra is headroom for slower, high-Infectiousness Trials.

At these values the model has 41,198 deaths in the Scoring window against 55,286 observed. Its curve is too flat: it peaks a week late at under half the observed weekly deaths, then declines too slowly. Yorkshire and The Humber (1,595 against 4,744) and the North West (3,535 against 7,773) are furthest below; the South East is above (9,115 against 7,192). Both Fit parameters are national, so they may not remove the regional mismatch.

### Launch

From `projects/covid/` in the `covid` worktree, on login1, in tmux so the fitter outlives the session. If the fitter dies, run the same command again: it resumes the Study.

```bash
tmux new -d -s covid-first "OMP_NUM_THREADS=1 PYTHONUNBUFFERED=1 ../../.venv/bin/june-fit fit fit.yaml 2>&1 | tee ~/Work/covid_first_fitter.log"
../../.venv/bin/june-fit status fit.yaml
```

## The second Fit: tests before launch

Steps are those of `plans/covid-second-fit.md`.

### Step 1, slot split (accepted 2026-12-20)

Splitting weekday 09:00-17:00 at 13:00, without visits, against the same configs unsplit. Deaths in the Scoring window, at the check Trial's values (Infectiousness 0.42, Ignition offset 0):

| Seed | Unsplit | Split | Change |
|---|---|---|---|
| The check Trial's | 41,198 | 38,787 | -5.9% |
| 1001 | 40,853 | 39,711 | -2.8% |
| 1002 | 38,746 | 38,726 | -0.1% |

Between seeds 1001 and 1002 the unsplit deaths differ by 5.2%, so any effect of the split is within seed noise. Three seeds can't rule out a fall of a few percent. Hybrid workers still make one choice per day. Runs: `/nobackup/klcn31/covid_fit_check/slot_split` and `/nobackup/klcn31/covid_fit_check/noise`.

### Step 2, visit rates (accepted 2026-12-20)

**The `relatives` network.** The world doesn't record relatives, so `scripts/build_relatives.py` invents every link: parents and their adult children living in different households, plus grandchildren aged 10-17 in their grandparents' lists. On Hamilton the network is in `/nobackup/klcn31/covid_fit_check/visits/relatives_by_people` (seed 2020). An earlier attempt in `visits/relatives` is flawed and must not be used: it left 13% of children unplaced, mostly those with a parent over 150 km away.

| Input | Source |
|---|---|
| Distance to a mother living elsewhere; share of adults with one (38.7% in GB, 3.7% abroad) | ONS ad hoc 12685: Understanding Society wave 9, England 2017-18, by travel time |
| Number of children | ONS, Childbearing for women born in different years 2020, women born in 1949 |
| Km for each travel time; mothers' survival by the child's age (fitted to the 38.7%); spread of the age gap; split of three or more children | `[GUESS]` |

20.0M of 51.6M adults were to get a parental home, and 95.5% of them did. Half of mothers are dead at a child's age of 51, which looks early, so links may thin out too soon with age. The age gap averages 28 years (quartiles 24, 28, 31).

| Distance (km) | 0-8 | 8-25 | 25-60 | 60-150 | 150-500 |
|---|---|---|---|---|---|
| Wanted share of links | 38.5% | 19.9% | 12.1% | 10.9% | 18.6% |
| Placed | 39.4% | 19.9% | 10.9% | 10.4% | 19.3% |

About two thirds of people aged 25 and over in households have relatives (63-76% by age group), with 1.0 to 1.7 entries per person on average, counting those with none.

**Measured shares.** 13 simulated days from 2020-02-06 with encounters logged, at the rates now in `schedules.yaml`. Share of people aged 15 and over in a Household visit, unless stated:

| | Target | Measured |
|---|---|---|
| Weekday | 21% | 21.2% |
| Weekend | 32% | 32.4% |
| Over-65s, average day | 32.4% | 32.5% |
| In Family visits, average day | half | 13.0% |
| In Friend visits, average day | half | 12.9% |

Someone in both kinds on one day counts in both. The log holds only hosts and guests, so who else was at home is drawn by `visit_rates.py`, and the shares are partly modelled. A visit has 1.4 guests on average on weekdays and 1.5 at weekends. The run peaked at 124 GiB on 16 ranks. Run: `/nobackup/klcn31/covid_fit_check/visits/both_rates`; world: `/nobackup/klcn31/covid_fit/gb_2020_relatives/world_state_gb_2020_relatives.h5`.

### Step 3, lockdown reduction (accepted 2026-12-20)

Two Policies in `templates_second/policies.yaml` cut both kinds of visit: `household_visits_lockdown_uk` (23 March to 31 May, compliance 0.75) and `household_visits_june_uk` (June, compliance 0.53). Target: 90% and 70% fewer people going to someone else's home. Two short runs (jobs 19912929 and 19912930, 18 min each) compared the guests agreed each day with those who went:

| Phase | Target | Weekday | Weekend | Whole week |
|---|---|---|---|---|
| 23-30 March | 90% | 91.1% | 90.3% | **90.8%** |
| 28-31 May | 90% | 91.1% | 90.3% | **90.8%** |
| 1-8 June | 70% | 72.5% | 70.8% | **71.8%** |

- On 20-21 March, before any Policy on visits, every agreed guest went.
- The falls are slightly above target, as expected: shielding also stops some visits (6% on 22 March, its first day). Compliance was left as it is, because the targets are themselves estimates.
- Family visits fall more than Friend visits (about 92% against 90% in lockdown, 75% against 70% in June), because they have fewer guests.
- The host is away for about 23-26% of guests still going in lockdown, and 17-20% in June: JUNE2 lets a visit go ahead with any two people.
- The runs had almost no infections, so any further fall from symptom isolation isn't measured.
- JUNE2 logs visits when they are agreed, before Policies act, so its own log can't show the falls. The runs used a separate build of `0072654` that also logs who attends. The patch, build, configs and `measure_fall.py` are in `/nobackup/klcn31/covid_fit_check/visits/lockdown/`.

### Step 4, full model (accepted 2026-12-22)

One full-length run of `templates_second/` with infections recorded, at the provisional values (Infectiousness 0.44, Non-residential factor 1.5, Grocery beta 0.5, Ignition offset 0) and the first check Trial's seed. Job 19914492: 2 h 40 on 16 ranks, peak 112 GiB. Loss 22,124; the first Fit's best is 21,387, at offset -4. Run, `measure_infections.py`, `reweight.py` and `measure.out`: `/nobackup/klcn31/covid_fit_check/full_model`.

Weekly GB deaths:

| | Observed | Step 4 | First check Trial |
|---|---|---|---|
| Growth, weeks of 8 → 15 → 22 March | ×8.2, ×4.3 | ×4.5, ×3.0 | ×3.2, ×2.4 |
| Week of 12 April → week of 10 May | -65% | -54% | -16% |
| Total, March to June | 55,286 | 75,292 | 41,198 |

Share of infections, and R by infectors' date of infection:

| | Early (15 Feb - 6 Mar) | Lockdown (April-May) |
|---|---|---|
| Household | 18% | 65% |
| Grocery | 1.9% | 12.5% |
| Care home | 0.5% | 11% |
| Household visits | 0.9% | 0.5% |
| R | 3.60 | 0.66 (ratio 5.4) |

- Visits' share is small but accepted as plausible, the more so as visits fall in lockdown. Of visit infections, 46% are in Friend visits, 33% in Family visits and 22% of children taken along or people at home.
- Grocery's lockdown share matches the plan's estimate of 12%, far below the third at which the factor would be suspect.
- **Initial values** for `fit_second.yaml`, by reweighting the infections (first order, no immunity or saturation): Infectiousness 0.40, factor 2.0, Grocery beta 0.5 give an early R of 4.1 and a lockdown R of 0.62, for faster early growth, a steeper fall and fewer deaths. Bounds unchanged; their top corner gives an early R of about 23.
- **Limits:** 6 h and 180G per Trial, against the first Fit's 3 h and 144G. There, Trials took up to 1.7 times and used up to 1.3 times its check Trial's 1 h 44 and 104 GiB, and 5 of 155 hit 3 h.
