# Raw sources: provenance

The Target preparation scripts read only these copies and the world file. Nothing here may be edited: replace a file by copying in its new source and updating this note.

Copied 2026-12-13 (`cp -p`; file times kept). `~` is the laptop home folder.

| File | Rows | Source path | sha256 | Read by |
|---|---|---|---|---|
| `df_total_clean.csv` | 437 | `~/Documents/Black_Death/Analyse_events/data/df_total_clean.csv` | `cf1b69f5ec4874a7e0d30abcd639f82cf5e1a332b0155e73294a030a0d46cdb5` | `build_court_roll_windows.py`, `match_targets.py` (Court rolls, cleaned) |
| `Deaths_cleaned_with_nearest_manor_and_distance.csv` | 4,902 | `~/Documents/Black_Death/Analyse_events/data/Deaths_cleaned_with_nearest_manor_and_distance.csv` (same bytes as `~/Documents/Black_Death/Deaths/output/`) | `fb53ff8ccc9d899522ae02174bd7992143fdc4de144fa339d9d531e903b89608` | `match_targets.py` (cleaned priest file) |
| `Black Death Predicted Death Dates 1st Pass 25 Feb 2026.csv` | 5,235 | `~/Documents/Black_Death/Deaths/Data/Black Death Predicted Death Dates 1st Pass 25 Feb 2026.csv` | `5822e39ca0660c4546dfe2564bbde9c45e0b048a798adde90b262fa6fa7c3ff3` | `match_targets.py` (raw priest file: "collated by lapse" flag) |
| `BG2.csv` | 247 | `~/Documents/Black_Death/Deaths/Data/BG2.csv` | `536db179fe901658fc20b4f94ffffb4aed2595dfae62fb48ed4bbe927ee51ebe` | lag-kernel derivation (death to institution, Lichfield) |
| `CleanPriests.csv` | 187 | `~/Documents/Black_Death/Deaths/Data/CleanPriests.csv` | `d03bca8c1a636f146e62f5d06c01003676862cb30c94d8aa467ef36fa352d315` | lag-kernel derivation (presentation to institution) |

Check a copy against its source: `sha256sum <source path>`.

## World

`~/Documents/MAY2/MAY/output/Medieval_lay_subsidies/world_state_medieval_with_fairs_full.h5` (13 Dec, lodging fallback), sha256 `77d6ad233bc235ff7ecf9405119f18f09befc0779f498476248c4b07088ce2e2`. If the world's sha256 changes, rerun the preparation and review the Target changes.

## Filters and rows dropped

Court rolls (`df_total_clean.csv`, 437 entries, 92 MDR ids):
- MDR id `X` (no manor): 8 dropped. No entry lacks latitude or longitude. 429 kept at 91 manors.
- Pure leets, frankpledges, portmoots and views with no deaths (rule 2): 28 courts ignored.
- Windows built ([court-roll-windows.md](../court-roll-windows.md) rules): 327 at 77 manors.
- Manor more than 3 km from every Region: 0 windows dropped. 327 Court roll Targets.

Priest deaths (cleaned file, 4,902 records): 24 dropped (a record may meet more than one filter):
- "collated by lapse" (raw file): 15;
- institution date before presentation date: 9;
- no presentation, institution or death date: 0.

4,878 Priest deaths kept, at 3,455 Regions (institution 3,838, presentation 809, death 231).

Targets dated outside [run start, Data cut-off] are kept; the Evaluator leaves them out at scoring.

## Lag-kernel parameters

Not yet derived from `BG2.csv` and `CleanPriests.csv` (plan Phase 3). Basis so far: [cost-method.md](../../docs/cost-method.md) section 2.

## Rerun

From `projects/plague/data/`:

```
uv run --no-project --with pandas,h5py,scipy python build_court_roll_windows.py
uv run --no-project --with pandas,h5py,scipy python match_targets.py <world.h5>
git status --short .   # no change to the committed Target files
```

On 2026-12-13 this reproduced `court-roll-windows.csv`, `court-roll-targets.csv` and `priest-death-targets.csv` byte for byte.
