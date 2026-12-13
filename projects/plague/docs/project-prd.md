# PRD: Plague project

Ticket: [Write PRD: Plague project](https://github.com/gavdoubleu/june_fit/issues/44). Map: [Map: plague fit of the Medieval world, handoff-ready for NCC](https://github.com/gavdoubleu/june_fit/issues/38). Glossary: `../CONTEXT.md`, core `../../../CONTEXT.md`.

The **Evaluator** is specified in [cost-method-prd.md](cost-method-prd.md) and is not restated here. This PRD covers everything around it: data, Target preparation, templates, `fit.yaml`, the checks and the handoff record. NCC values (environment, sbatch resources, Trial layout, budgets, sampler) come from [Set up the rat-coupled plague run on NCC](https://github.com/gavdoubleu/june_fit/issues/66).

## Problem Statement

The plague fit has been decided piece by piece across about 25 tickets. The pieces sit on six unmerged branches, in smoke-run folders with hard-coded laptop paths, and in an external `Analyse_events` folder. No Evaluator exists. There are no templates or `fit.yaml`, so nobody can launch the fit with one command, and nobody can hand it to NCC without re-reading the whole map.

## Solution

One **Project** folder, `projects/plague/`, built on main from the merged branches:
- the raw data, copied in with provenance;
- Target preparation scripts that read only that copy;
- the Evaluator;
- JUNE2 config templates made from the full-world smoke config, with Fit parameters and every machine-specific path as Jinja variables;
- a `fit.yaml` whose `run_vars` hold the paths, so a local and an NCC `fit.yaml` differ only in `run_vars`, `execution` and `minimiser`;
- a handoff record saying how to launch and what a Trial costs.

Local readiness means that `june-fit validate` passes and the Evaluator has been run by hand on the two full-window smoke runs. The first real Trial runs on NCC.

## User Requirements

### Starting state

1. I require the unmerged plague branches (Targets for the lay-subsidies world, rat network for the lay-subsidies world, visit schedules, full-world smoke, fair lodging fallback) merged to main before any build work, so that the build starts from one agreed state.
2. I require stale artefacts built for the 9 July or southwest worlds (full-world Court roll Targets, southwest slim fixtures, the old rat network) removed or clearly marked stale on merge, so that nothing scores against the wrong world.

### Data and provenance

3. I require the raw source files the Target preparation reads (the cleaned court-roll table, the raw and cleaned priest files, the lag-sample files) copied into the project's data folder, so that preparation does not depend on the external `Analyse_events` folder.
4. I require a provenance note beside the copy giving each file's source path, sha256 and the date copied, so that the copy can be checked against its origin.
5. I require the provenance note to name the world file (path and sha256) the Targets were matched against, so that a world rebuild shows the Targets need checking.
6. I require the preparation scripts to read only the in-project copy and the world file, so that rerunning them gives the committed Targets.
7. I require rerunning the preparation on the current world to reproduce the committed Target files exactly, so that the Targets are reproducible.
8. I require the presentation-date lag kernel worked out once in preparation, by fitting the direct death-to-presentation pairs (the deconvolution of the death-to-institution lag by the presentation-to-institution lag was tried and rejected as ill-posed: see `data/raw/README.md`), with its parameters and derivation recorded, so that the Evaluator's default for it has a stated basis (Evaluator PRD requirement 9).
9. I require the open Evaluator defaults (Background floor ε, recorded-death kernel width) chosen in the Evaluator build ticket and recorded with a reason, so that they are not left implicit. Starting points: ε = 0.01, recorded-death kernel lognormal with a scale of about 3 d.

### Evaluator

10. I require the Evaluator built as specified in [cost-method-prd.md](cost-method-prd.md), so that one spec governs scoring.
11. I require its scoring settings defaulted in `fit.yaml`'s evaluate command to the decided values: Shares 0.5 / 0.5 / 0 / 0, Tenant fraction 0.18, shift range [−30, +120], Data cut-off 1350-01-30, Lost-court taper 21 d / 5 d, μ floor 0.01, so that the first Study uses the agreed settings and any change shows as a new Evaluator id.
12. I require the Evaluator run by hand on the two full-window smoke runs (seeds 1348 and 1349, lay-subsidies world), with the loss, terms per source, chosen shift, diagnostics and wall time recorded in the handoff record, so that it has been tested on real full-world output before NCC.
13. I require that hand-run check to report the Tenant-fraction diagnostic and the count of Priest-death Regions with no simulated deaths, so that a badly set Tenant fraction or a wrong Region match shows up before the fit.
14. I require evaluation of one full-window run to take well under a minute, measured in the hand-run check, so that scoring is negligible beside a run of several hours.

### Templates

15. I require the templates made from the full-world smoke config plus the `Fair_lodging_monastic` schedule, with no calendar-drop workaround, so that Trials run the config that was smoke-tested on the 13 Dec world.
16. I require the four Fit parameters as Jinja placeholders: `animal_bite_transmissibility`, `respiratory_transmissibility`, `rat_to_human_transmissibility`, and `human_to_rat_deposition` (one placeholder in all three deposition stages), so that each coupling is fitted as decided.
17. I require every YAML file under the template dir rendered (`render_glob` covers all `*.yaml`), so that any file can take a path or parameter without changing the glob.
18. I require every config path inside the templates to be absolute, through `{{ config_dir }}` for the Trial's own configs and `run_vars` for machine files (world, calendar events and catchment rules, rat graph, rats plugin `.so`), so that JUNE2 needs no particular working directory and no laptop path is left in a template.
19. I require the rats plugin's output directory set to a folder inside `{{ trial_dir }}`, so that each Trial's 2 GB rats state lands in its own Trial dir and never collides with another's.
20. I require the human seed at Weymouth `S006617` (100 exposed on 1348-06-02) and the rat seed at node 360638, as smoke-tested, so that seeding matches the decisions.
21. I require the run window 1348-06-01 → 1350-03-01 fixed in the templates, not a Fit parameter or run_var, so that the window cannot drift between Trials.
22. I require the restored `freeze_traveller_when_sick` policy and the rats round-down (threshold 0.5) in the templates, so that Trials match the full-world smoke run.

### fit.yaml

23. I require a `fit.yaml` with the four Fit parameters on log scale, at the decided bounds and initial values (`animal_bite_transmissibility` 0.015 [1e-5, 0.15]; `respiratory_transmissibility` 0.02 [3e-3, 0.3]; `rat_to_human_transmissibility` 1.5 [0.15, 15]; `human_to_rat_deposition` 0.05 [5e-3, 0.5]), so that the fit explores the agreed space.
24. I require `seed_policy: per_trial`, so that every Trial runs with its own RNG seed.
25. I require `run_vars` holding every machine-specific path (JUNE2 binary, world, calendar files, rat graph, rats plugin `.so`, Targets data dir), so that moving to NCC means editing `run_vars` and nothing in the templates.
26. I require the run command to call JUNE2's `disease_sim` directly with the world, the Trial's rendered `simulation.yaml`, `--runs-dir` inside the Trial dir and `{seed}`, so that there is no wrapper script to maintain.
27. I require the evaluate command to call the Evaluator with `--trial-dir`, `--data`, `--out {result_path}` and every scoring setting as a flag, so that the core's drift guard and rescore cover all of them.
28. I require `execution`, `minimiser` (sampler, `n_trials`) and `max_concurrent` left as clearly marked placeholders filled by the NCC ticket, so that no guessed NCC value passes for a decision.
29. I require `june-fit validate` on the local `fit.yaml` to pass: it renders the initial values, every rendered YAML parses, every Fit parameter and run_var is used, so that the templates and spec are known to be consistent.
30. I require the JUNE2 pin (`sticky-venues-port` `a5fe82d`) and the rats plugin commit (`a6aa897` plus its local `stepper.cpp` edit) stated in the handoff record, so that NCC builds the same Model.

### Handoff record

31. I require a short README in the project giving: what each file is; how to regenerate the Targets; how to validate; how to launch the fit with one command; and how to find the best Trial, so that someone new can run it without the map.
32. I require the record to state per-Trial cost from the laptop smoke runs (about 3.7 h wall with two runs sharing a machine, 8 GB peak RSS, about 1.2 GB events plus 2.1 GB rats state), marked as laptop numbers until the NCC ticket replaces them, so that NCC sizing has a starting point.
33. I require the record to list the external inputs each machine needs (world and its sha256, calendar CSVs, rat graph, JUNE2 build, rats plugin build against the same HDF5 as `disease_sim`), so that NCC setup has a checklist.
34. I require the record to point to the decisions (cost method, Court roll windows, Tenant fraction, rat seasonality, fair lodging fallback) by link, not restate them, so that it stays short and does not drift.

## Implementation Decisions

- **Modules:**
  - **Branch merge:** merges the six plague branches; resolves the `CONTEXT.md`, `court-roll-windows.md` and data-file overlaps; drops or marks stale world artefacts.
  - **Raw data copy and provenance:** copies the source files in once, with hashes; the existing preparation scripts (Target matching, Court roll windows) are repointed at the copy.
  - **Lag-kernel derivation:** one script in preparation (`data/derive_lag_kernels.py`); writes kernel parameters into the provenance and the Evaluator defaults.
  - **Evaluator:** the modules listed in the Evaluator PRD (output reader, lag kernel, Priest-death scorer, Court-roll scorer, rate scorer, shift search, CLI). The output reader reads the JUNE2 `a5fe82d` events layout and is the only module that knows it.
  - **Templates:** the full-world smoke config, made portable: absolute paths via `config_dir` / `run_vars`, rats output inside `trial_dir`, the four placeholders, the fair lodging schedule.
  - **fit.yaml:** local paths in `run_vars`, `seed_policy: per_trial`, NCC-owned sections as placeholders.
  - **Handoff record:** README plus the hand-run Evaluator results.
- No core change. The core never names plague code. Linked deposition stages use one Jinja placeholder, as already supported.
- No JUNE2 source change. Big-output trimming (rats state, `population_networks`) is for the NCC ticket.
- A smoke run is one Trial: one run, one seed. No pooling.

## Testing Decisions

- Tests check external behaviour only: inputs in, loss / terms / chosen shift / failure out. No private names, no patching (as in the core suite).
- Tested: the **Evaluator** modules only, with unit cases as listed in the Evaluator PRD's Testing Decisions.
- End-to-end Evaluator test: a small slice of a full-window smoke run's events file (only the datasets the output reader uses, a few MB, cut to a subset of people and Regions that includes Priest-death and Court-roll Regions), committed as a test fixture; the test checks the result shape, a finite loss and a shift in range. The southwest slim fixtures are retired.
- Not tested by code: Target preparation (checked by the exact-reproduction requirement), templates and `fit.yaml` (checked by `june-fit validate`), the handoff record.
- Prior art: the SEIR example's evaluator and its tests; the core `loss` tests.

## Out of Scope

- NCC environment, sbatch resources, Trial layout (serial or MPI), `n_trials`, `max_concurrent`, sampler choice, storage and output trimming: [Set up the rat-coupled plague run on NCC](https://github.com/gavdoubleu/june_fit/issues/66).
- Running a full Trial locally through the core, and a new short fixture run: the smoke runs cover it.
- Launching the fit.
- Tests for the Target preparation scripts and the templates.
- Any JUNE2 or core source change.
- Everything listed under Out of Scope on the map and in the Evaluator PRD.

## Further Notes

- The smoke runs were on the 12 Dec world (`034fd8f7…`), and the templates target the 13 Dec rebuild (`77d6ad23…`). The map says Targets and the rat network built on the 12 Dec world still fit, so the hand-run check stays valid. The first NCC Trial is the first run of these templates.
- At initial values the smoke runs kill about 47–48 % and the south dies about 150 d before the records, so the hand-run check will likely pick a shift near +120 and flag the edge. That is expected, not a bug.
- `validate` renders into scratch. Its check that every Fit parameter and run_var is used catches a path that is still hard-coded once its run_var is unused.

## Unresolved questions

None for this PRD. Evaluator defaults (requirement 9) are settled in its build ticket; NCC values in the NCC ticket.
