# PRD: Plague Evaluator

Decisions and reasoning: [cost-method.md](cost-method.md). Glossary: `../CONTEXT.md`, core `../../../CONTEXT.md`. Ticket: [Plague cost method: port the conformal p-value cost or redesign](https://github.com/gavdoubleu/june_fit/issues/41). Map: [Map: plague fit of the Medieval world, handoff-ready for NCC](https://github.com/gavdoubleu/june_fit/issues/38).

Scope: the **Evaluator** for the plague **Project** (scoring one **Trial**) and the one-off preparation of its **Targets**. The rest of the plague Project (templates, `fit.yaml`, handoff) belongs to [Write PRD: Plague project](https://github.com/gavdoubleu/june_fit/issues/44).

## Problem Statement

The plague fit needs a loss that scores a JUNE2 run of the **Medieval world** against four **Data sources**: **Priest deaths**, **Court rolls**, **Overall mortality rate** and **Overall morbidity rate**. The old `Analyse_events` cost has several problems:
- it mixes a conformal p-value with raw squared rate errors, whose scales differ by about 10⁶, using hand-tuned weights;
- it skips settlements with no simulated deaths, which rewards a Trial where plague never arrives;
- it scores priests by a filled-in date with arbitrary offsets (−21 d, −7 d);
- it anchors the calendar at 1348-06-13.

Correlated observations within a source must not swamp the other sources simply because there are more of them.

## Solution

A script inside the plague Project. It reads a Trial's JUNE2 slim events output and the prepared Targets, and gives each Data source a likelihood on the deviance scale:
- **Priest deaths:** the log-density of each recorded reference date under the settlement's simulated death times, convolved with a one-sided lag kernel for the date's reference type and mixed with a **Background floor**.
- **Court rolls:** a Poisson deviance against **Tenant fraction** × simulated deaths in each window, with censored terms: one-sided for lower-bound entries, two-sided (lower bound plus a **Lost-court taper** cap) for interval entries.
- **Rates:** Gaussian on the target rate and its stated sd.

The terms are combined with the core `combine`: each is normalised by its observation count and weighted by its **Share**, giving a power (weighted composite) likelihood. The Evaluator searches whole-day **Day-0 shifts** in a configured range and keeps the shift with the lowest combined loss. It writes the loss, the terms per source and diagnostics with core `write_result`. All scoring settings sit on the evaluate command in `fit.yaml`, so changing one changes the **Evaluator id** and earlier Trials can be **rescored**.

## User Requirements

### Targets (preparation)

1. I require a one-off preparation step that turns the raw priest and court-roll spreadsheets into tidy Target files in `projects/plague/data/`, so that the Evaluator never parses raw archive data.
2. I require a provenance note next to the prepared files, giving the source paths, the date prepared, every filter applied and the count of rows each filter dropped, so that the Targets can be audited.
3. I require Priest deaths kept only where their settlement is a **Region** of the Medieval world, so that out-of-world priests never count (neither as zero nor as a penalty).
4. I require each Priest death to carry its **raw reference date** and **reference type**: the presentation date if the record has one, else the institution date, else the recorded death date. The filled-in date is not used, so that the arbitrary −21 d and −7 d offsets go and records with both dates use the closer one.
5. I require records "collated by lapse" excluded, so that a lag of about six months, of unknown length, does not pass as a few weeks.
6. I require records whose institution date falls before their presentation date excluded and logged, so that year errors (e.g. Tolpuddle, −352 d) are not scored.
7. I require Court roll entries kept only where their manor is a Region of the Medieval world, so that the same in-world rule holds for both sources.
8. I require each Court roll entry to carry its Region, window start, window end, recorded death count and kind (**exact**, **interval** or **lower bound**), so that the Evaluator only counts and scores. How windows are set, and how vague dates are handled, follow `projects/plague/data/court-roll-windows.md` (from [Court roll windows and vague dates](https://github.com/gavdoubleu/june_fit/issues/42)).
9. I require the lag kernel for presentation-based dates worked out once during preparation by deconvolving the death-to-institution lag by the presentation-to-institution lag with the median fixed at 5 d, with the result and its derivation recorded in the provenance note, so that the kernel has a stated basis. The free deconvolution is ill-posed (median about 2 d) and the 8 distinct direct pairs are too few to fit alone (`data/raw/README.md`).

### Reading the Trial

10. I require the Evaluator to read the Trial's slim JUNE2 events output (deaths, infections, population) as set out in [Plague JUNE2 output: what the Evaluator can read](https://github.com/gavdoubleu/june_fit/issues/39), so that it needs no JUNE2 source change.
11. I require each simulated death assigned to the person's home Region (home `geo_unit_id`), not taken from `is_dead` or `death_time`, which are stale, so that deaths land on the right settlement.
12. I require simulated event times mapped to calendar date run `start_date` (1348-06-01) + time + Day-0 shift, since JUNE2 event `time` counts days from `start_date`, so that one rule places every simulated event on the calendar.
13. I require missing or malformed output to produce a failed result (core `write_failure`) and exit code 1, so that the core records a **Model failure**.

### Scoring

14. I require each Priest death scored as −2 log f(r), where f(r) = (1 − ε) · (1/N) · Σᵢ k_type(r − shift − tᵢ) + ε / L, the tᵢ are the N simulated death times in the priest's Region, L is the length in days of the scoring window [run start, **Data cut-off**], and k_type is the lag kernel for the reference type. This gives a real likelihood of the recorded date. Default ε is 0.01; reasons and the shift's sensitivity to ε in `cost-method.md`, section 2.
15. I require the lag kernels for institution- and presentation-based dates to be one-sided (zero for negative lags): lognormal for institution-based dates (default σ = 0.935, scale = 23.05 d, from Lichfield BG2, n = 228) and lognormal for presentation-based dates (default σ = 1.819, scale = 5 d, from requirement 9). This mimics the real gap between a death and the record of it. Recorded death dates use a normal kernel, mean 0, sd 1 d, since the date itself is known.
16. I require a Region with no simulated deaths to score its Priest deaths at the Background floor alone, so that a Trial in which plague never reaches settlements with records is penalised heavily but finitely.
17. I require each exact Court roll entry scored by Poisson deviance with expected count μ = Tenant fraction × simulated deaths in that Region and window, and μ floored at a small value (default 0.01), so that the many entries recording zero deaths are not always charged.
18. I require each lower-bound Court roll entry scored as −2 log P(Y ≥ y | μ) from the Poisson survival function, so that it only costs when the simulation gives too few deaths.
18a. I require each interval Court roll entry scored as the lower-bound term of requirement 18 plus −2 log P(Y ≤ y | μ_taper) from the Poisson CDF, where μ_taper = Tenant fraction × Σᵢ w(aᵢ) over the Region's simulated deaths in the window, aᵢ is the court date minus the death time, and w(a) = 1 / (1 + exp((a − m) / s)) is the **Lost-court taper** (default m = 21 d, s = 5 d), so that a court after a possibly lost court is charged for too many recent deaths but never for deaths early in its window.
19. I require each rate scored as ((simulated − target) / sd)², with target and sd set in `fit.yaml`, so that a ball-park figure is a stated Gaussian likelihood and not a raw squared error.
20. I require the Overall mortality rate to be simulated deaths / population of the whole Medieval world, and the Overall morbidity rate to be persons ever infected / that population, so that they match the glossary.
21. I require the Evaluator itself, at scoring time, to leave out Priest deaths dated past the Data cut-off and Court roll windows ending past it, so that no shift in range scores data the run cannot cover. It must also leave out Priest deaths dated before the run `start_date` (read from the run config) and Court roll windows ending before it, with the counts left out at each end reported in diagnostics. The Target files keep all of these, so changing the run start or the cut-off needs no Target rebuild. For a Court roll window ending before the run start, at shifts ≥ 0 no simulated death can fall in such a window, so its μ would sit at the floor: a fixed penalty for every Trial that only shifts near −30 ease, pulling the shift search to the lower edge whatever the parameters. ([PR #68](https://github.com/gavdoubleu/june_fit/pull/68) review, issue 2).

### Combining

22. I require the loss to be core `combine` over the four sources. Each source's observation count is the number of scored observations (Priest deaths kept; Court roll entries kept; 1 for each rate), not a sum of deaths, so that each source is normalised per observation.
23. I require the Shares set on the evaluate command, defaulting to Priest deaths 0.5, Court rolls 0.5, Overall mortality rate 0, Overall morbidity rate 0, so that the first Study fits to records alone.
24. I require a source with Share 0 still computed and reported, so that its value is visible without it steering the fit.
21b. I require the Evaluator to leave out, at scoring time, the Court roll entries whose matched Region lies in an **Excluded county** (a setting, `--excluded-counties`; Kent, Durham, Herefordshire and Cheshire from 2026-12-16), with the count left out reported in diagnostics, so that counties whose world population is mostly guessed do not set the death level the fit pulls towards. Their Priest deaths are still scored: each Region's death-time density is normalised by its own death count, so they measure timing, not level. Their simulated deaths still count towards the overall rates. The county is the Region's parent unit in the world, written into `target-regions.csv` by Target preparation; the Target files keep every record.

25. I require every scoring setting (Shares, ε, Excluded counties, lag kernel parameters, Tenant fraction, μ floor, Lost-court taper midpoint and width, rate targets and sds, shift range, Data cut-off) passed on the evaluate command in `fit.yaml`, not read from a side file, so that any change changes the Evaluator id and the core's drift guard and rescore work.

### Day-0 shift

26. I require the Evaluator to try every whole-day Day-0 shift in the configured range (default [−30, +120], confirmed in [Revisit run window and Day-0 shift after the rat-coupled smoke run](https://github.com/gavdoubleu/june_fit/issues/48)) and keep the one with the lowest combined loss, so that the epidemic's calendar placement is not a Fit parameter.
27. I require ties broken by the shift closest to 0, so that the result is deterministic.

### Result

28. I require the result to hold the loss, the term for each source (raw deviance, observation count, Share, weighted contribution) and the chosen shift, so that each Trial's score can be broken down.
29. I require diagnostics holding the loss at every shift tried, simulated mortality and morbidity rates, total simulated deaths, the count of Priest-death Regions with no simulated deaths, the number of Priest deaths scored at (or near) the floor alone, and the Tenant-fraction-implied total of court-roll deaths against the recorded total, so that edge cases and a badly set Tenant fraction show up.
30. I require a flag in diagnostics when the chosen shift sits on a range edge, without failing the Trial, so that a pinned optimum is visible.
31. I require a non-finite loss to be written as a failure, so that the core treats it as a Model failure.

### Speed and robustness

32. I require one Trial's evaluation to take well under a minute on the full output, so that scoring is negligible beside a 1 h 40 m run. Kernel sums are needed per shift, so the code computes once per Region and only shifts the evaluation points.
33. I require the Evaluator to run with only the project's dependencies (numpy, scipy, h5py or pandas as needed, and `june_fit.loss`) and no import from the old `Analyse_events` code, so that the project stands alone.

## Implementation Decisions

- **Modules** (deep, pure where possible):
  - **Target preparation:** raw spreadsheets plus the world's Region ids give tidy Priest-death and Court-roll Target files plus provenance. Run once and committed with the data.
  - **Output reader:** a Trial's events file gives simulated death times per Region, the ever-infected count and the population. Its only contact with the JUNE2 format.
  - **Lag kernel:** reference type and parameters give a vectorised log-density over lags ≥ 0.
  - **Priest-death scorer:** Targets, death times per Region, kernels, ε, L and shift give a deviance plus counts for diagnostics.
  - **Court-roll scorer:** Targets, death times per Region, Tenant fraction, floor and shift give a deviance (exact, interval and lower bound).
  - **Rate scorer:** simulated value, target and sd give a deviance.
  - **Shift search:** a function of shift giving per-source deviances; the search returns the best shift, its terms and the loss curve.
  - **CLI entry:** parses settings, wires the modules, calls `combine`, writes the result or failure.
- Interface follows the core convention: `python evaluate.py --trial-dir {trial_dir} --data {data_dir} --out {result_path}` plus the scoring settings as flags.
- `combine` is used as is. Share 0 is already allowed. Observation counts are always positive because each source has at least one row; preparation fails if a source would be empty.
- The core `poisson_deviance` is called with the lower floor. The censored term is plague-only and lives in the project, not the core.
- The project code never comes back into the core, and the core never names it.
- Each Trial is one run (one RNG seed). No pooling of repeats.

## Testing Decisions

- Tests check external behaviour only: given prepared Targets and synthetic death times or events files, check the loss, terms, chosen shift and failure results. No private names and no patching, as in the core suite.
- Tested modules:
  - **lag kernel**: normalisation, zero below 0, parameters;
  - **Priest-death scorer**: records dated outside [run start, Data cut-off] are left out and counted; floor-only Region equals −2 log(ε/L); denser deaths near the date give a lower deviance; a later shift moves the optimum as expected;
  - **Court-roll scorer**: exact matches the core Poisson; lower bound costs about 0 when the simulation exceeds y; interval: deaths early in the window cost nothing, recent deaths above y cost; zero counts with μ ≈ 0 cost about 0; windows ending before the run start or past the Data cut-off are left out and counted in diagnostics;
  - **Rate scorer**;
  - **Shift search**: recovers a known synthetic shift; edge flag; tie rule;
  - **Target preparation**: in-world filter, lapse and negative-lag exclusions, provenance counts;
  - **CLI**: failure on missing output; result shape.
- An end-to-end test uses `projects/plague/tests/fixtures/trial/`: a 1.2 MB cut of the full-window smoke run (seed 1348), the reader's datasets only, people of every Court-roll Region and the 300 Priest-death Regions with most Priest deaths (`tests/fixtures/make_fixture.py`).
- Prior art: `examples/seir/evaluate.py` and its tests, and the core `june_fit.loss` tests.

## Out of Scope

- The old conformal p-value cost and any comparison with `Analyse_events` v3 results (deprecated).
- Choosing Shares from effective information (overdispersion, Francis-style reweighting, curvature adjustment, synthetic likelihood): see `docs/v2-goals.md`, "Loss and Shares".
- Repeat runs per Trial and re-running the top Trials with several seeds after the fit.
- A time-varying lag (lags lengthen later in the epidemic, r = 0.14) and diocese-specific lags.
- Court roll window construction and vague dates: [Court roll windows and vague dates](https://github.com/gavdoubleu/june_fit/issues/42).
- Choosing the Tenant fraction: settled in `projects/plague/data/tenant-fraction.md` (0.2; sensitivity fits at 0.13 and 0.25). The Evaluator only takes it as a setting.
- Templates, `fit.yaml`, the NCC handoff and JUNE2 source changes.

## Further Notes

- On the lay-subsidies world the files `court-roll-targets.csv` and `priest-death-targets.csv` hold 327 Court roll Targets and 4,878 Priest deaths (`projects/plague/data/court-roll-windows.md`). At scoring (requirement 21), 15 court windows ending before the run start and 25 ending past the cut-off are left out, as are 3 Priest deaths past the cut-off, so 287 court Targets (76 manors, 77 Regions) and 4,875 Priest deaths are scored. With Share 0.5 each, a scored court entry weighs about 17 times as much as a Priest death.
- With the rates at Share 0, the Tenant fraction alone sets the death level that the Court rolls pull towards. The Tenant-fraction diagnostic (requirement 29) is the check.
- Of the Priest deaths, 3,835 are institution-based, 809 presentation-based and 231 recorded deaths. Each is matched to its nearest Region by latitude and longitude; the file's `MBD_Temp_ID` is not used.
- The output format depends on the JUNE2 branch chosen in [JUNE2 branch for the plague fit: sticky_venues features vs slim output](https://github.com/gavdoubleu/june_fit/issues/49). The output reader isolates that.

## Unresolved questions

- Rate targets and sds, for any later Study that turns the rates on.
