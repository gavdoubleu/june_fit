"""Write a plague-free rat initial state from the seeded one: the seed node's row reset to the disease-free row.

gen_initial_state gives every node the same disease-free row and overrides only the seed node (init_config.yaml),
so the plague-free state is the seeded state with that one row replaced by any other node's. Refuses if the seeded
state differs from the disease-free row anywhere but the seed node. Used by the Seed-offset Fit (ncc/fit_seed_offset.yaml),
where plague enters through people only.

    python make_plague_free_state.py SEEDED.h5 OUT.h5 --seed-node 360638
"""

import argparse
from pathlib import Path

import h5py
import numpy as np

DATASET = "initial_state"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("seeded", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--seed-node", type=int, required=True)
    args = parser.parse_args()
    if args.out.exists():
        parser.error(f"{args.out} exists; remove it first")

    with h5py.File(args.seeded, "r") as seeded:
        state = seeded[DATASET][:]
    disease_free_row = state[0 if args.seed_node != 0 else 1]
    differing = np.flatnonzero((state != disease_free_row).any(axis=1))
    if list(differing) != [args.seed_node]:
        raise SystemExit(f"expected only node {args.seed_node} to differ from the disease-free row, got {differing[:10]}")

    state[args.seed_node] = disease_free_row
    with h5py.File(args.out, "x") as out:
        out.create_dataset(DATASET, data=state)
    print(f"wrote {args.out}: {state.shape[0]} nodes, all equal to the disease-free row")


if __name__ == "__main__":
    main()
