# Rat network and initial state for the full world

Answers [Rebuild the rat network for the full world](https://github.com/gavdoubleu/june_fit/issues/56). Built 2026-12-11.

## Files

Not in git; in `JUNE2/data/data_plague/` (also untracked there).

| File | Size | sha256 |
|---|---|---|
| `rat_network_sparse_full_world.h5` | 49 MB | `fce9ad5e6a5c0e27b8f5818322bcd6d313574d383ca7110c59fe08ba38021cfa` |
| `initial_state_sparse_full_world_seeded.h5` | 80 MB | `7b22a4d3260d8d6278fbeb86f1eded51eee6b2762cb311403c92ec4e5f1bcbf4` |
| world: `world_state_medieval_with_fairs_full.h5` (9 July) | 1.3 GB | `4de1921382d0a8b51e2292ee55ac8bebfe8ff9caf8fbcfb219630041a654a6f5` |

They replace `rat_network_sparse.h5` and `initial_state_sparse_seeded_23.h5`, which belong to the 5 July world. The pair must be used together, and only with this world.

Here: `rats_plugin.yaml` (the smoke run's, with the new paths), `init_config.yaml` (the doubled seed), `builder.diff`.

## Rebuild

```bash
cd ~/Documents/Black_Death/Rat_network_builder
~/.conda/envs/MAY/bin/python build_combined_graph.py    # 27 s
cp rat_network_sparse_full_world.h5 ~/Documents/June_plus_plus/JUNE2/data/data_plague/

cd ~/Documents/June_plus_plus/JUNE2                      # paths in rats_plugin.yaml are relative to here
~/Documents/Black_Death/Rats/Simulation/cpp/build/gen_initial_state \
  ../june_fit/projects/plague/data/rat-network/rats_plugin.yaml --seed-node 415792
```

`Rat_network_builder` is at `0dce43c` plus **uncommitted edits**: earlier ones (50 % of land cells, a third of venues, `ROUGH GROUND` blocked) and `builder.diff`. Rats is at `a6aa897`.

`builder.diff`: world is the 9 July one; land (HLC) nodes get no venue id; new output name; world file name stored in `/metadata`.

## Checks

**Builder.** Before the change, it was re-run on the 5 July world. Venue nodes match the existing network (same ids, same positions). Land cells differ by about 30 of 230,000 (419 cells deleted under manors, not 442); cause not found.

**Network.**

| | Old | New |
|---|---|---|
| Nodes (land + venue) | 868,335 (230,249 + 638,086) | 868,064 (230,273 + 637,791) |
| Undirected edges | 1,986,698 | 1,985,924 |
| Separate components (largest) | 37,795 (8,163) | 37,808 (8,161) |

- Land nodes: no venue ids. Venue nodes: one each, all unique, all in the world.
- Every venue node lies inside the scatter square of its venue's manor (median 40 m from the centroid, max 1.1 km). On the old network, 12 % of nodes were within 0.01° of latitude of the manor their id has in the full world.
- All 19,710 manors have at least one venue node.

**Seed.** Node **415792**, at Weymouth (50.6140, −2.4531), 8 m from the old seed node, in manor `TEMP005602`, where the human cases are seeded. It is the only node of the initial state that differs from the disease-free state.

**Takeoff.** Rats-only, round-down on (0.5), 638 days, seasonality on, no human pressure. The seed node's cluster (29 venues, 1 land cell) is a separate component, so it was run alone, with `plague_rats_cpp`.

| Seed | Nodes with RI > 0.5 | Peak RI (cluster) |
|---|---|---|
| ×0.5 (the old 5 / 0.5 / 5) | 8, then dies out by day 42 | 10 |
| ×0.7, ×0.8, ×0.9 | all 30 | 125–128 |
| **×1 (RI 10, HII 1, FI 10)** | **all 30 by day 42** | **128, day 84** |
| ×1.5, ×2 | all 30 | 130 |

So the doubled seed takes off, and needs no increase. Takeoff starts between ×0.5 and ×0.7.

## Not tested

- A coupled run in JUNE2 with these files: [Smoke-run the rat-coupled config on the full world](https://github.com/gavdoubleu/june_fit/issues/58).
- MPI. `realBuildPartition` gives every node without a venue to rank 0, so rank 0 would now own all land nodes.

## For the coupled run

This world has a venue type the 5 July one lacked: `monastic_house` (291 nodes). The smoke run's sidecar does not name it, so it takes the default (0.01 deposition, as `church`; households are 0.1). Guest houses, fairs, markets and lords' land already did.
