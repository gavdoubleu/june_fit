# Plan: Rat seed on a fitted day, and a Burn-in of the rat initial state

> Source PRD: `tmp/prds/rat-seed-and-burn-in.md` (grilling session 2026-12-14). Terms: `projects/plague/CONTEXT.md`
> and the Rats glossary `Simulation/cpp/CONTEXT.md`.

## Architectural decisions

Durable decisions that apply across all phases:

- **Repositories**: the Rats C++ code (`/home3/klcn31/Work/Rats/Rats/Simulation/cpp`) gets the Rat seed and the
  Burn-in. The plague project here gets only config, templates and data. No change to the june_fit core, the
  Evaluator or JUNE2 (unless phase 1 says JUNE2 must change, which becomes its own task). No commits unless asked.
- **Rat seed config**: an optional `rat_seed:` block in the rats YAML, loaded all-or-nothing into `SimConfig`.
  Fields: `day` (days since the run start, the same clock as the seasonality), `nodes` (an explicit list of node
  indices), and three amounts with no defaults (infected rats, hosted infectious fleas, free infectious fleas).
  Exact field names are decided in phase 2 and documented in the Rats README.
- **Rat seed semantics**: adds only, taking nothing from other compartments. RI += rats. HSI += rats × HSS/RS at
  that node at that moment (0 if RS = 0). HII += hosted. FI += free. Every other compartment and node is unchanged
  bit for bit. Applied once, before the first sub-step whose start time is ≥ `day`, identically on every rank.
- **Rat seed module**: one pure function (config, full state vector, network size) → state. Knows nothing about
  time, MPI or JUNE2. The plugin and `plague_rats_cpp` share it.
- **Burn-in**: whole network, the plugin's own Stepper, integrator, dt, round-down, ODE parameters and phases. Zero
  human pressure, stochastic infection off. Runs whole years and stops at the first year whose year-on-year change
  is below the tolerance, within [min, max] years. Change = max over nodes and compartments of
  |Δ| / max(|prev|, floor). Fails at max years. Refuses an infected start (RI, RR, any exposed or infectious flea)
  and an existing output path.
- **Seasonal state file**: `initial_state_sparse_lay_subsidies_seasonal.h5`, next to the existing seeded and
  plague-free pair, paired with `rat_network_sparse_lay_subsidies.h5`.
- **Run dates fixed**: 1 June 1348 → 1 March 1350 for every Fit, so one burned-in state (t = 0 = 1 June) serves
  every Trial.
- **Zoonotic fit**: Rat seed at nodes 360638, 360658, 360666, 360655, each with 10 RI, 1 HII and 10 FI. No human
  seed. `rat_seed_day` is an integer Fit parameter on [0, 150] starting at 0. It uses the Seed-offset evaluate line
  (shift 0/0, Data cut-off 1350-02-28). Couplings unchanged. Own `templates_zoonotic/` directory, symlinked like
  `templates_seed_offset/`.
- **`fit.yaml` untouched**: it stays on the seeded, off-orbit state.

---

## Phase 1: Check that JUNE2 runs with no human seed

**User stories**: 26 (prerequisite)

### What to build

A short check on the existing plague setup (smoke scale) that JUNE2 starts and runs with no human seed. Try an
empty bulk seeds CSV first, then the bulk-CSV key removed from the seed config. Record which form works, so phase 7
can use it. If neither works, stop and raise it as a separate JUNE2 task before phase 7.

### Acceptance criteria

- [x] A JUNE2 plague run with no human seed has been run, and the result (works / which form / error) is recorded
- [x] The chosen no-seed form is written down for phase 7, or a separate JUNE2 task has been raised

### Result (2026-12-14)

Both forms work. Set-up: `fit_zoonotic_check.yaml` rendered with `end_date` cut to 1348-06-04, and the Trial run
line (`mpiexec -n 8`, `build-noprof/disease_sim`) on cpu9. Jobs 1226252 and 1226253 each took 34 s. Run dirs:
`~/Work/plague_ncc_smoke/no_human_seed_{a_empty_csv,b_no_key}/`.

- **A, empty bulk CSV (header only):** exit 0, `[AUDIT] ... seeds (0)`, 3 days stepped.
- **B, `bulk_csv:` key removed and no CSV:** exit 0, `seeds (0)`, 3 days stepped.

The two runs' day-2 statistics are identical: 6 people infected (by rat fleas from the old seeded rat state), and 0
deaths. Nothing in JUNE2 stops a run that has no infected people.

**Decision for phase 7: form B.** `templates_zoonotic/infection_seeds.yaml` is a real file with no `bulk_csv:` key,
and the directory has no bulk seed CSV. The absence of a human seed is then visible in the YAML, and `render_glob` has
no CSV to cover.

---

## Phase 2: Rat seed through the standalone runner

**User stories**: 1–10, 13, 14, 16

### What to build

The end-to-end Rat seed path in Rats without JUNE2. The `rat_seed:` block is parsed into `SimConfig`, the pure seed
function applies it to the state, and `plague_rats_cpp` applies it once in its step loop at the first step whose
start time is ≥ `day`. A config without the block behaves exactly as now.

### Acceptance criteria

- [x] New doctest file: exactly the configured RI, HII, FI are added at each listed node, HSI rises by rats × HSS/RS,
      RS = 0 gives no HSI rise, and all other compartments and nodes are bit-identical
- [x] Out-of-range nodes and negative amounts throw
- [x] IO tests: the block's values load, a config with no block has no seed, an incomplete block throws
- [x] `plague_rats_cpp` with a seed runs and shows the seed landing on the configured day. Without a seed, output is
      unchanged against the existing regression baseline
- [x] Existing Rats test suite green

### Result (2026-12-14)

Fields: `day`, `nodes`, `infected_rats`, `hosted_infectious_fleas`, `free_infectious_fleas` (Rats README, Config YAML
reference). Module `include/plague_rats/rat_seed.h`: `apply_rat_seed` / `validate_rat_seed` (pure), plus
`PendingRatSeed` (the "once, at the first step with t ≥ day" rule, for the plugin to reuse in phase 3) and
`describe_rat_seed` (the log line). Unknown keys in the block are rejected too. The runner also refuses a `day` after
`t_end`. Runner check on a 5-node ring (`~/Work/plague_ncc_smoke/rat_seed_runner/`): without a seed the output is
byte-identical to a HEAD build. With a day-3 seed it is identical before t = 3, and the t = 3 snapshot holds exactly the
seed. Serial suite green in `build-seed/` (MPI build not rerun: phase 3).

---

## Phase 3: Rat seed in the JUNE2 plugin

**User stories**: 10–12, 15, 35

### What to build

The plugin holds the optional seed and an applied flag. It applies the seed in `advance` before sub-stepping, at
the first sub-step whose start time is ≥ `day`, then sub-steps from there. `initialise` checks the day (≤ run end),
the nodes and the amounts on every rank, so a bad seed throws everywhere alike. The seed is logged at start-up and
when it lands. The Rats README's plugin section documents the `rat_seed:` block.

### Acceptance criteria

- [x] Plugin test on a small graph: the seed is absent before the sub-step at day *d* and present after it, and is
      applied once only across many `advance` calls
- [x] A seed day after `t_end` throws in `initialise`
- [x] MPI plugin test: a seeded run over several ranks stays bit-identical to the serial reference across the seed
      day, and the per-day rank-hash check passes
- [x] Log lines at start-up and when the seed lands give day, nodes and amounts
- [x] Rats README documents the block, its fields and semantics
- [x] Serial and MPI builds and test suites green

### Result (2026-12-14)

The plugin holds a `PendingRatSeed` and calls it before each sub-step in `advance`. `initialise` runs
`validate_rat_seed` and the new `check_rat_seed_day` (shared with `plague_rats_cpp`) on every rank. Tests: in
`test_plugin`, a seed at day 1.1, which lands mid-slot at t = 1.29167, matches a hand-seeded Stepper bit for bit after
every slot over 10 days, and equals the unseeded run before that point. Also in `test_plugin`: a day after `t_end` and
a node outside the network throw. In `test_plugin_mpi`, a seed at day 2.3 on nodes [3, 11, 17] stays bit-identical to
the one-rank reference over 6 days, with the per-day hash check passing. The serial suite is green in `build-seed/`.
`test_plugin_mpi` is green under 1, 2 and 4 ranks in `build-mpi/`.

---

## Phase 4: Burn-in module and CLI

**User stories**: 17–25

### What to build

A Burn-in function (initial state, graph, ODE parameters, round-down config, dt, min/max years, tolerance →
state at the last whole year, years run, last change) driving the existing Stepper disease-free. A thin new
executable reads the rats config and a plague-free starting state, takes the output path and Burn-in limits as
flags, runs the Burn-in, writes through the existing initial-state HDF5 writer, and prints the years run and the
final change. Defaults are decided here (suggested: min 3 years, tolerance 1e-4) and passed explicitly in the
documented run.

### Acceptance criteria

- [x] New doctest file on a small seasonal graph: stops at or after min years, reported change is below the
      tolerance, one more year from the output changes the state by less than the tolerance
- [x] It fails when max years is reached without convergence
- [x] It refuses a starting state with any RI, RR or exposed or infectious flea
- [x] The CLI refuses an existing output path, and prints years run and final change
- [x] Rats test suite green

### Result (2026-12-14)

`burn_in()` in `include/plague_rats/burn_in.h` / `src/burn_in.cpp`; CLI `tools/burn_in.cpp` (target `burn_in`).
Defaults: min 3 years, max 20, tolerance 1e-4, floor 1.0 (animals). It uses Euler always, as the plugin does
(the plugin ignores `integrator`). It restarts the seasonal clock at 0 each year, and `dt` must divide 365. The CLI
needs `--start` (it does not use the config's `initial_state_h5`). It refuses an existing `--out` before loading and
again before writing. `test_burn_in` (5 cases) runs on a 5-node graph with an extra edge and default (seasonal)
parameters. CLI checked on the 5-node ring with the `templates_seed_offset/rats_plugin.yaml` settings (dt 0.2,
round-down on): it converges in 5 years (change 1.4e-5), refuses the seeded ring IC (RI at node 0) and an existing
output, and at max years it fails without writing (`~/Work/plague_ncc_smoke/burn_in_cli/`). The serial suite is green
in `build-seed/`; `test_plugin_mpi` is green under 1, 2 and 4 ranks in `build-mpi/`. README documents the tool.

---

## Phase 5: Build the seasonal state and record where it came from

**User stories**: 24, 32, 34 (partly)

### What to build

Run the Burn-in tool on the whole network with the template's rats config (~25 min, one rank). Its input is the
plague-free state and its output is `initial_state_sparse_lay_subsidies_seasonal.h5`. Run the one-off data check:
the plague-free state plus a day-0 ×1 seed at 360638 equals the old seeded state plus 10 RS and 40 HSS. Record in
the rat-network README: the new file's sha256, starting file, config, years run, final change, the result of the
data check, that any change to the ODE parameters or phases needs a new Burn-in, and that `fit.yaml` starts
off-orbit.

### Acceptance criteria

- [ ] The seasonal state file exists next to the existing pair, written once (not overwritten)
- [ ] Converged within max years. Sanity check: per-node RS, hosted susceptible fleas, free fleas and larvae are close to
      the one-node orbit figures in the PRD (RS ~30, ~0.5 fleas per rat, FI-free ~82, larvae ~60)
- [ ] The one-off data check passes, and its result is recorded
- [ ] The rat-network README holds the provenance entries listed above

---

## Phase 6: Move the Seed-offset Fit to the seasonal state

**User stories**: 31 (partly)

### What to build

Point `fit_seed_offset.yaml` and `fit_seed_offset_check.yaml` at the seasonal state and update the comments about
the rat initial state. Change nothing else.

### Acceptance criteria

- [ ] Both specs name the seasonal state, and their comments describe it
- [ ] The diff touches only `rat_initial_state` and its comments
- [ ] Both specs still load and render (`june-fit` dry render or equivalent)

---

## Phase 7: Zoonotic fit with a Rat seed

**User stories**: 26–31, 33, 34 (partly)

### What to build

A new `templates_zoonotic/` directory symlinked to `templates/`, except for:

- its own rats plugin config with the `rat_seed:` block (`day` from `rat_seed_day`; nodes and amounts fixed)
- seed files with no human seed, in the form found in phase 1

`fit_zoonotic.yaml` and its check gain:

- the `rat_seed_day` parameter
- the Seed-offset evaluate line
- the new templates directory
- `render_glob` covering any rendered seed file
- the seasonal state
- rewritten header comments

Couplings and the zero human-to-human transmission stay as they are. Rebuild the Rats MPI build on cpu7 against the
same HDF5, yaml-cpp and OpenMPI as `disease_sim`, and update the Rats pin comments. Record the choice of the 4 seed
nodes in the rat-network README.

### Acceptance criteria

- [ ] Rendering a Trial puts `rat_seed_day` into the plugin config's `rat_seed.day` and leaves no human seed
- [ ] Main `templates/` unchanged, and `fit.yaml` unchanged
- [ ] The Zoonotic specs' evaluate line is identical to the Seed-offset Fit's
- [ ] The MPI plugin build is rebuilt from the new Rats commit, and the pin comments name it
- [ ] The rat-network README records the 4 seed nodes and why they were chosen
- [ ] The june_fit test suite is green

---

## Phase 8: One-Trial Zoonotic check on NCC

**User stories**: 36

### What to build

Run `fit_zoonotic_check.yaml` (seed day 0) on NCC. Confirm from the Trial log that the Rat seed is logged at start-up
and lands on day 0 at the 4 nodes, then look at whether the epizootic takes off. The full Fit is not launched.

### Acceptance criteria

- [ ] The check Trial completes, and its log shows the seed landing on day 0
- [ ] The takeoff result (people infected, when it dies out or peaks, the loss against the Seed-offset Fit) is
      reported to the user
- [ ] If it dies out at Weymouth: the next step proposed is the `human_to_rat_deposition` upper bound, not the seed
