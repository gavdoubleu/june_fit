# Rat network and initial state for the lay-subsidies world

Answers [Rebuild the rat network for the lay-subsidies world](https://github.com/gavdoubleu/june_fit/issues/63). Built 2026-12-13. Same method as [Rebuild the rat network for the full world](https://github.com/gavdoubleu/june_fit/issues/56) (9 July world), which it replaces.

## Files

Not in git; in `JUNE2/data/data_plague/` (also untracked there).

| File | Size | sha256 |
|---|---|---|
| `rat_network_sparse_lay_subsidies.h5` | 41 MB | `01032a619f95cd166d67658c4af322899244a833ac856dbce859e460b3906326` |
| `initial_state_sparse_lay_subsidies_seeded.h5` | 69 MB | `5933c40e85a021c132529586fcbba06d8ea191b88d00b7e60d68aa5985a2a07d` |
| `initial_state_sparse_lay_subsidies_plague_free.h5` (14 Dec) | 69 MB | `897616a303498cf39c2d844ebf16b3dae606e91003b9e6a6d86c26b0ebe83ac3` |
| `initial_state_sparse_lay_subsidies_seasonal.h5` (14 Dec) | 69 MB | `c8de3831660ba40eff6c06a18248c3d850a6f38c394b8e8abfb5f71a381c61ef` |
| world: `Medieval_lay_subsidies/world_state_medieval_with_fairs_full.h5` (12 Dec; built from, now replaced) | 1.1 GB | `034fd8f7c7290c54661a7c70e3d3db759193bb9c9323626a4a81e010282919a6` |
| world: `Medieval_lay_subsidies/world_state_medieval_with_fairs_full.h5` (13 Dec, lodging fallback; in use) | 1.1 GB | `77d6ad233bc235ff7ecf9405119f18f09befc0779f498476248c4b07088ce2e2` |

The pair still fits the 13 Dec world: venue ids, types and positions are the same, except 4 venues in `S005294` and `S008996`, which are not rat nodes ([fair-lodging-fallback.md](../fair-lodging-fallback.md)). No rebuild needed.

They replace `rat_network_sparse_full_world.h5` and `initial_state_sparse_full_world_seeded.h5` (9 July world; left in place, stale). The pair must be used together, and only with this world.

Here: `rats_plugin.yaml` (paths point at the new pair), `init_config.yaml` (the doubled seed, unchanged), `builder.diff` (the 9 July builder change, still applied).

## Rebuild

```bash
cd ~/Documents/Black_Death/Rat_network_builder
~/.conda/envs/MAY/bin/python build_combined_graph.py \
  --world ~/Documents/MAY2/MAY/output/Medieval_lay_subsidies/world_state_medieval_with_fairs_full.h5 \
  --out rat_network_sparse_lay_subsidies.h5                # 25 s
cp rat_network_sparse_lay_subsidies.h5 ~/Documents/June_plus_plus/JUNE2/data/data_plague/

cd ~/Documents/June_plus_plus/JUNE2                      # paths in rats_plugin.yaml are relative to here
~/Documents/Black_Death/Rats/Simulation/cpp/build/gen_initial_state \
  ../june_fit/projects/plague/data/rat-network/rats_plugin.yaml --seed-node 360638
```

`Rat_network_builder` is at `0dce43c` plus **uncommitted edits**: earlier ones (50 % of land cells, a third of venues, `ROUGH GROUND` blocked) and `builder.diff`. No new builder edit: world and output are passed as flags (the script's defaults still name the 9 July world). Rats is at `a6aa897`.

## Checks

**Network.**

| | 9 July world | Lay-subsidies world |
|---|---|---|
| Nodes (land + venue) | 868,064 (230,273 + 637,791) | 746,328 (230,257 + 516,071) |
| Land cells deleted under settlements | 419 | 434 |
| Undirected edges | 1,985,924 | 1,625,367 |
| Separate components (largest) | 37,808 (8,161) | 38,661 (3,179) |

- Land nodes: no venue ids. Venue nodes: one id each, all unique, all in the world. Graph symmetric.
- Every venue node lies inside the scatter square of its venue's settlement (median 41 m from the centroid, max 634 m).
- All 20,733 settlements have at least one venue node.
- Venue nodes by type: land 250,532; household 230,060; guest_house 20,252; lords_land 10,645; church 3,097; market 604; fair 530; monastic_house 351.

The world has fewer venues, so there are fewer venue nodes and edges, and the largest component is smaller.

**Seed.** Node **360638**, a `land` venue (as the old seed was) in settlement `S006617` (50.6203, −2.4510), 715 m from the old seed. `S006617` is Weymouth: the world builder's `port_manor_map.csv` names it so, and its `temp_to_s_lookup.csv` maps the old seed settlement `TEMP005602` to it. Settlement names changed (`TEMPnnnnnn` → `Snnnnnn`/`Rnnnnnn`), so `TEMP005602` is not in this world. The node is the nearest `land` node to the old seed. It is the only node of the initial state that differs from the disease-free state (RS 11.9, RI 10, HII 1, FI 10).

**Plague-free state.** `initial_state_sparse_lay_subsidies_plague_free.h5` is the seeded state with node 360638's row reset to the disease-free row that every other node has, so every node is equal (`make_plague_free_state.py`, which refuses if any other row differs). It pairs with the same rat network. The Seed-offset Fit (`../../ncc/fit_seed_offset.yaml`) uses it: there plague enters only through people at Weymouth, on the Seed offset date.

**Seasonal state.** `initial_state_sparse_lay_subsidies_seasonal.h5` is the **Seasonal disease-free state** (Rats glossary) for t = 0 of a run starting on 1 June 1348: the plague-free state run forward whole years by the Rats `burn_in` tool until it is on its yearly orbit. Pairs with the same rat network. Plan: `../../../../plans/rat-seed-and-burn-in.md`, Phase 5.

- Tool: Rats `e0487ee`, `Simulation/cpp/build-seed/burn_in`, one rank on NCC (`-p cpu`, 8 cores), 14 Dec.
- Start: `initial_state_sparse_lay_subsidies_plague_free.h5` (sha256 above).
- Config: `../../templates_seed_offset/rats_plugin.yaml` with the graph and start paths filled in (its `rng_seed` and `stochastic_flea_infection` are ignored: the Burn-in is deterministic). So: Euler, dt 0.2, round-down on (threshold 0.5), the template's `ode_params` and seasonality phases, no human pressure. Rendered copy and log: `~/Work/plague_ncc_smoke/seasonal_burn_in/` on NCC (not in git).
- Command: `burn_in rats.yaml --start <plague-free> --out <seasonal> --min-years 3 --max-years 20 --tolerance 1e-4 --floor 1`.
- Year-on-year change (max over nodes and compartments of |Δ| / max(|previous|, 1)): year 1 169.6, year 2 5.4e-3, year 3 4.6e-4, **year 4 3.9e-5**: converged in 4 years. About 78 s a year.
- Per node, against the one-node orbit (RS 30.1, hosted susceptible fleas 15.7, about 0.5 per rat, free fleas 82, larvae 60): RS 30.08 at every node; hosted susceptible fleas mean 17.2 (1–99 %: 12.4–23.0), 0.57 per rat; free fleas mean 80.6 (62.4–102.7); larvae mean 59.4 (46.8–73.3); juveniles 3.28. Fleas vary between nodes because they cross edges, so they depend on a node's neighbours; rats do not move. No infection, NaN or negative value; no node has RS = 0.

**Any change to the ODE parameters, seasonality phases, dt, round-down or the run start date (1 June) needs a new Burn-in**: the file is on the orbit of those settings only. `fit.yaml` still starts on the seeded, off-orbit state (`initial_state_sparse_lay_subsidies_seeded.h5`: 4 fleas per rat, no free fleas), on purpose, so its Trials stay comparable.

**Seed data check** (14 Dec). The Rat seed's semantics reproduce the old seeded state: the plague-free state plus a day-0 seed at 360638 of 10 infected rats, 1 hosted and 10 free infectious fleas (Rats `apply_rat_seed`) equals `initial_state_sparse_lay_subsidies_seeded.h5` plus 10 RS and 40 HSS at that node, exactly (error 0), with no other node or compartment differing. The 10 RS and 40 HSS are the rats the old seed took from RS (and their 4 fleas each); the seed adds instead. HSI is 40 in both. Check program: `~/Work/plague_ncc_smoke/seasonal_burn_in/seed_check.cpp`. On the seasonal state the same seed adds only about 5.7 HSI (0.57 fleas per rat), not 40.

**Zoonotic Rat seed.** The Zoonotic fit (`../../ncc/fit_zoonotic.yaml`) starts on the seasonal state, with no human
seed, and adds plague through the Rats `rat_seed:` block (`../../templates_zoonotic/rats_plugin.yaml`) on day
`rat_seed_day`, a Fit parameter. It seeds 4 nodes: **360638** (the old seed node, above) and its 3 nearest graph
neighbours, **360658** (11.2 m), **360666** (11.7 m) and **360655** (33.8 m). 360638 has 4 graph neighbours in all.
The fourth, 360637 (41.2 m), is not seeded. All five are `land` venue nodes in the Weymouth cluster (venues 397125,
397078, 397053, 397062; 360637 is 397135). Each gets the old seed's amounts, ×1: 10 infected rats, 1 hosted and 10
free infectious fleas, so the cluster starts in 4 places, not 1. Amounts and nodes are fixed, not fitted
(plan `../../../../plans/rat-seed-and-burn-in.md`, Architectural decisions). Distances are haversine on the graph's node coordinates.

**Takeoff.** Rats-only, round-down on (0.5), 638 days, seasonality on, no human pressure. The seed node's cluster (40 Weymouth venues, 3 land cells) is a separate component, so it was run alone, with `plague_rats_cpp`. The seeded excess over the disease-free state (RI, HII, FI) was scaled; RS keeps total adults.

| Seed | Nodes with RI > 0.5 | Peak RI (cluster) |
|---|---|---|
| ×0.5 | 5, then dies out by day 14 | 8 |
| ×0.7 | all 43 by day 70 | 172, day 98 |
| **×1 (RI 10, HII 1, FI 10)** | **all 43 by day 63** | **176, day 91** |
| ×2 | all 43 by day 56 | 181, day 77 |

So the doubled seed takes off and needs no increase. Takeoff starts between ×0.5 and ×0.7, as on the 9 July world.

## Not tested

- A coupled run in JUNE2 with these files: [Smoke-run the rat-coupled config on the full world](https://github.com/gavdoubleu/june_fit/issues/58).
- MPI. `realBuildPartition` gives every node without a venue to rank 0, so rank 0 would own all land nodes.

## For the coupled run

- The human seed names `TEMP005602` (`smoke/rats/config/infection_seeds.yaml`, `smoke/config/bulk_seeds_plague.csv`, `JUNE2/data/data_plague/bulk_seeds_plague.csv`). On this world it must name `S006617`.
- `monastic_house` (351 nodes) is not named in the smoke run's sidecar, so it takes the default (0.01 deposition, as `church`; households are 0.1).
- The Weymouth cluster is an island: rats reach other settlements only through human coupling, as on the 9 July world.
