# Rat network and initial state for the lay-subsidies world

Answers [Rebuild the rat network for the lay-subsidies world](https://github.com/gavdoubleu/june_fit/issues/63). Built 2026-12-13. Same method as [Rebuild the rat network for the full world](https://github.com/gavdoubleu/june_fit/issues/56) (9 July world), which it replaces.

## Files

Not in git; in `JUNE2/data/data_plague/` (also untracked there).

| File | Size | sha256 |
|---|---|---|
| `rat_network_sparse_lay_subsidies.h5` | 41 MB | `01032a619f95cd166d67658c4af322899244a833ac856dbce859e460b3906326` |
| `initial_state_sparse_lay_subsidies_seeded.h5` | 69 MB | `5933c40e85a021c132529586fcbba06d8ea191b88d00b7e60d68aa5985a2a07d` |
| `initial_state_sparse_lay_subsidies_plague_free.h5` (14 Dec) | 69 MB | `897616a303498cf39c2d844ebf16b3dae606e91003b9e6a6d86c26b0ebe83ac3` |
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
