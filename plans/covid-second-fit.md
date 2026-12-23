# Plan: the second COVID Fit

> Decisions from the design sessions of 2026-12-18, written before any of the first Fit's results were used. Terms:
> `projects/covid/CONTEXT.md` and the root `CONTEXT.md`. Visits are designed in `plans/covid-household-visits.md`.
> Anything in neither plan stays as in `plans/covid-first-fit.md`. Estimates of R and venue shares here are without
> visits.

## In short

Against the first Fit, add two Fit parameters, the **Non-residential factor** and the **Grocery beta**, and add
**Household visits** as fixed inputs, with a Policy that cuts them from 23 March. The other Policies only change to name
the visit activity. This Fit runs in parallel with the first, from its own spec and templates.

## Why the first Fit is expected to miss

The model needs more contrast between transmission before and during lockdown. Infectiousness scales both together, and
the Ignition offset mostly shifts the curve in time.

The first Fit's check Trial (Infectiousness 0.42, offset 0) against the Targets, GB weekly deaths:

| | Model | Observed |
|---|---|---|
| Growth, weeks of 8 → 15 → 22 March | ×3.2, ×2.4 | ×8.2, ×4.3 |
| Week of 12 April → week of 10 May | 3,892 → 3,284 (−16%) | 8,795 → 3,060 (−65%) |

The smoke run `/nobackup/klcn31/covid_fit/smoke_core_scaling/n16/run` has the same contacts and Policies at
Infectiousness 0.45, and recorded every infection. There, R from April to late May is about 0.8. Infections in May were
56% in households, 24% in grocery, 14% in care homes and 2% in offices.

## Decisions

### Fit parameters

| Fit parameter | Bounds | Scale | Initial | Against the first Fit |
|---|---|---|---|---|
| Non-residential factor | 0.5 to 5 | log | 1.5 | new |
| Grocery beta | 0.1 to 2 | log | 0.5 | new |
| Infectiousness | 0.1 to 1.0 | log | 0.44 | bounds were 0.1 to 2.0, initial 0.42 |
| Ignition offset | −21 to +14 whole days | linear | 0 | unchanged |

- **Initial values were set after test step 4** (2026-12-22). It ran at the provisional values (factor 1.5, Grocery beta
  0.5, Infectiousness 0.44): early R 3.6, lockdown R 0.66. Early growth was too slow, lockdown deaths fell too little and
  total deaths were 36% too high. All three point to a higher factor and lower Infectiousness. Reweighting its
  infections, factor 2.0 and Infectiousness 0.40 give an early R of 4.1 and a lockdown R of 0.62.
- **Initial values went back to step 4's after step 5** (2026-12-23). The check Trial at the reweighted values had a loss
  of 51,518 against step 4's 22,124, and 96% too many deaths against 36%.
- **Bounds are unchanged by step 4.** Their top corner (Infectiousness 1.0, factor 5, Grocery beta 2) gives an early R
  of about 23 by reweighting, beyond any first-Fit Trial. The Trial time limit is set for it (`fit_second.yaml`).
- **Infectiousness upper bound:** at 1.0 the estimated early R is already 6.6 at factor 1 and 11 at factor 2. Higher
  values would mostly give slow runs that may hit the time limit.

### What the Non-residential factor multiplies

Both modes' betas in these matrices:

- **Scaled:** office, company, classroom, school, uni_groups_by_year, university, pub, gym, cinema, hospital,
  bus_line, train_line, tube_line.
- **Not scaled, own Fit parameter:** grocery (Grocery beta).
- **Not scaled:** household, care_home, student_dorms, boarding_school.
- **Left at 1.0:** default_contacts_matrix, coordinated_encounter and social_encounter. The template marks the two
  encounter matrices as unused, and no infection in the smoke run was at a venue type without its own matrix.

Care homes count as residential because otherwise raising the factor to speed up early growth would also raise
transmission among the most vulnerable people throughout lockdown.

### Other Venue betas stay at 1.0

JUNE1's ratios were considered and put in reserve. The user chose unit betas to keep inherited assumptions to a minimum:
JUNE1's betas were fitted to a different model.

The cost is grocery, the main non-residential venue still open in lockdown. Its unit beta is 5 times JUNE1's relative to
household (now handled by the Grocery beta, below).

Estimates from the smoke run, by reweighting its infections by venue (early: infectors infected 15 Feb to 6 Mar;
lockdown: 1 April to 31 May):

The factor multiplies grocery in this table:

| Non-residential factor | Early R ÷ lockdown R, unit betas | Same, JUNE1 ratios | Grocery share of lockdown infections, unit betas | Same, JUNE1 ratios |
|---|---|---|---|---|
| 1 | 3.7 | 4.7 | 23% | 5% |
| 1.5 | 4.4 | 6.1 | | |
| 2 | 5.0 | 7.4 | 36% | 10% |

These are first-order estimates from one run. They ignore immunity, household saturation and other knock-on effects, so
trust the direction more than the values. The guess that the data needs a ratio of about 4.5 to 5.5 is rough too.

### Grocery has its own Fit parameter

Grocery is taken out of the Non-residential factor, and its beta relative to household is fitted. Multiplied by the
factor, grocery's share of lockdown infections would climb from 23% at a factor of 1 to 54% at 5. Separate and at a beta
of 1, it stays near 20%. JUNE1's ratio is 0.2, within the bounds.

**Don't interpret the fitted value.** It trades off against the Non-residential factor: by the same reweighting, factor
2 with Grocery beta 1 and factor 3 with Grocery beta 3 both give an early ÷ lockdown R of 5.8. Fixing it at 1 was the
alternative; fitting was chosen because the aim is the best match.

| Non-residential factor | Grocery beta | Early R ÷ lockdown R | Grocery share of lockdown infections |
|---|---|---|---|
| 2 | 1 | 5.8 | 22% |
| 2 | 0.5 | 6.4 | 12% |
| 2 | 0.2 | 6.8 | 5% |

### The Behaviour factor is in reserve

A multiplier on transmission in every venue, households included, from mid-March. It was designed and then dropped from
this Fit, because the Non-residential factor may supply the contrast through something the model represents. If it comes
back, the agreed design is:

- One fitted value, in two steps on fixed dates: half the reduction from 16 March, all of it from 23 March, flat to
  30 June. A factor of 0.7 means ×0.85, then ×0.7.
- JUNE2 needs no change: dated temporal Policies with a `transmission_effects_file` of venue-scope `contact_intensity`
  rows, one per transmission mode, with no venue filter. These need `compliance_rate: 1`.
- The start date is not fitted, because it would trade off against the Ignition offset.

### Weekends fall on their real dates

JUNE2 starts its week on the run's first day, so the first Fit simulates 2020-02-06, a Thursday, as a Monday, and the
Ignition offset moves its weekends. Here `schedules.yaml` rotates the week to match the start date. Part of any difference
in loss from the first Fit comes from this.

### Policies: only visits are new

Compliance is already high: 100% for pubs, gyms and cinemas, 97% for schools, 83 to 100% for office workers. Most
remaining transmission is in places the Policies don't close, so harsher values would gain little.

## Setup

- **Runs alongside the first Fit,** which keeps going; launch doesn't wait for it. Don't change what it uses:
  `fit.yaml`, `templates/`, `evaluate.py`, or the `disease_sim` build.
- **Own templates.** Copy `projects/covid/templates/` to a new dir for this Fit.
- **Contact matrices.** The template is written by `projects/covid/scripts/build_contact_matrices.py`, so the factor
  goes in there. With the factor and Grocery beta at 1, the rendered configs must describe the same model as the first Fit's.
- **Own spec and trial root**, e.g. `fit_second.yaml` and `/nobackup/klcn31/covid_fit/trials_second`.
- **Same Evaluator.** Leave `evaluate.py`, the evaluate command and its run_vars unchanged, so that best losses can be
  compared with the first Fit's.
- **Budget:** 200 Trials, up from 150 because there are now four Fit parameters.

## No seeding from the first Fit

Its Trials ran a model without visits, so they can't be Seeded Trials here.

## Tests before launch

They can run alongside the first Fit. Nothing decided so far needs a JUNE2 change.

| Step | Run | What it must show |
|---|---|---|
| 1. Slot split, no visits | Full length, at the first check Trial's values and seed | Weekly deaths close to that Trial's; hybrid workers make one choice per day |
| 2. Visit rates | A few simulated weeks in February, encounters logged: Friend visits, then both kinds | 25% of people in visits per day (21% weekdays, 32% weekends), split 50/50 |
| 3. Lockdown reduction | Short runs starting just before 23 March and 1 June, attendance logged by a test build (JUNE2 logs visits before Policies act) | Falls of 90% and 70% in people going on visits |
| 4. Full model | Full length, infections recorded, at the provisional initial values | Visits' and grocery's shares of infections; run time and memory within limits |
| 5. Check Trial | One Trial through `june-fit` | The whole pipeline works |

**Step 5 passed** (2026-12-22, `fit_second_check.yaml`, job 19943869). One Trial at the then initial values (Infectiousness
0.40, factor 2.0, Grocery beta 0.5, offset 0, seed 24264267): run and Evaluator both exit 0, status `ok`, run ended
2020-06-30. 2 h 20 and 110 GiB peak, within the 6 h and 180G limits. Loss 51,518, against 22,124 for step 4, mostly
the South East (19,752) and London (10,341). Deaths 108,534 against 55,286 observed, 96% too high (step 4: 36%); every
Region over except Yorkshire and The Humber (3,578 vs 4,744) and the North East (2,927 vs 2,818). Reweighting step 4's
infections did not predict this rise; the seed also differs from step 4's. Trial: `/nobackup/klcn31/covid_fit_check/
trials_second/trial-0001`.

**Launched on a newer JUNE2 build** (2026-12-23): `e26dc84` (`encounter-plan-rework`), not the `0072654` of steps 1 to 5
and the first Fit. The steps were not rerun: the user knows the changes and expects roughly identical results.

Encounter logging stays off in full-length runs and Trials, because the file would be very large.

## Reading the result

The aim is the best match to the Targets with visits included, not to learn how much each change contributes. Report the
Non-residential factor as conditional on the visit assumptions: errors in those are partly absorbed by it.

0. **Rerun the best few Trials without visits.** This shows what visits do at those parameter values, not how well a
   refitted model without visits would match.
   If the split between Friend and Family visits was still a guess, also rerun the best Trial at 30% and 70% Family.
1. **Compare with the first Fit's best loss** to see what visits and the two new parameters buy together.
2. **Look at the spread of good combinations,** not only the best Trial (`june-fit landscape`). Parameters may trade off.
3. **Rerun the best Trial with infections recorded** and look at grocery's share of lockdown infections. Normal Trials
   record only deaths and hospital admissions. Above about a third, treat the fitted factor with suspicion. The estimate
   at the initial values is about 12%, without visits.

| If the Fit… | Then consider |
|---|---|
| puts too many lockdown infections in grocery | a lower upper bound on the Grocery beta, or JUNE1's ratios |
| pushes the factor to its upper bound, or deaths still fall too slowly | the Behaviour factor as a fifth Fit parameter |
| has a slow tail with the excess among care home residents | the care home beta, with care home deaths as a Target |
| matches GB but not the Regions | the Ignitions, not the betas |

## Still open

- **The regional mismatch.** In the check Trial, Yorkshire and The Humber had 1,595 deaths against 4,744 observed, while
  the South East had 9,115 against 7,192. All four Fit parameters are national, so they may not fix this. It was set
  aside as a separate question.
