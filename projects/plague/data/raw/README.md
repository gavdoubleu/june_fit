# Raw sources: provenance

The Target preparation scripts read only these copies and the world file. Nothing here may be edited: replace a file by copying in its new source and updating this note.

Copied 2026-12-13 (`cp -p`; file times kept). `~` is the laptop home folder.

| File | Rows | Source path | sha256 | Read by |
|---|---|---|---|---|
| `df_total_clean.csv` | 437 | `~/Documents/Black_Death/Analyse_events/data/df_total_clean.csv` | `cf1b69f5ec4874a7e0d30abcd639f82cf5e1a332b0155e73294a030a0d46cdb5` | `build_court_roll_windows.py`, `match_targets.py` (Court rolls, cleaned) |
| `Deaths_cleaned_with_nearest_manor_and_distance.csv` | 4,902 | `~/Documents/Black_Death/Analyse_events/data/Deaths_cleaned_with_nearest_manor_and_distance.csv` (same bytes as `~/Documents/Black_Death/Deaths/output/`) | `fb53ff8ccc9d899522ae02174bd7992143fdc4de144fa339d9d531e903b89608` | `match_targets.py` (cleaned priest file) |
| `Black Death Predicted Death Dates 1st Pass 25 Feb 2026.csv` | 5,235 | `~/Documents/Black_Death/Deaths/Data/Black Death Predicted Death Dates 1st Pass 25 Feb 2026.csv` | `5822e39ca0660c4546dfe2564bbde9c45e0b048a798adde90b262fa6fa7c3ff3` | `match_targets.py` (raw priest file: "collated by lapse" flag) |
| `BG2.csv` | 247 | `~/Documents/Black_Death/Deaths/Data/BG2.csv` | `536db179fe901658fc20b4f94ffffb4aed2595dfae62fb48ed4bbe927ee51ebe` | `derive_lag_kernels.py` (death to institution, Lichfield) |
| `CleanPriests.csv` | 187 | `~/Documents/Black_Death/Deaths/Data/CleanPriests.csv` | `d03bca8c1a636f146e62f5d06c01003676862cb30c94d8aa467ef36fa352d315` | `derive_lag_kernels.py` (death to presentation; presentation to institution, record only) |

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

Derived by `derive_lag_kernels.py` into [`lag-kernel-parameters.json`](../lag-kernel-parameters.json); these are the Evaluator's kernel defaults. One-sided lognormals (location 0) over days from death to the reference date, fitted by maximum likelihood:

| Reference type | σ | scale (d) | median of sample (d) | n | Sample |
|---|---|---|---|---|---|
| institution | 0.935 | 23.05 | 21 | 228 | `BG2.csv` (Lichfield), death to institution; the 19 rows with no death date dropped |
| presentation | 1.028 | 10.75 | 16 | 8 | `CleanPriests.csv`, death to presentation; the 9 pairs with a death date, less one listed twice (Harbledown, incoming name spelt Bertone and Berton) |

Recorded death dates use the narrow kernel set in the Evaluator build, not here.

**Why the presentation kernel is direct, not deconvolved** (decided 2026-12-13; the PRDs' first plan). Deconvolving death to institution (BG2, n = 228) by presentation to institution (`CleanPriests.csv`, positive lags, n = 186: σ 0.817, scale 14.75 d) by maximum likelihood gives σ 2.13, scale 2.35 d: a median of 2 d with a heavy tail. That conflicts with the direct pairs (median 16 d). The two lags are close in size and come from different dioceses (Lichfield and the South-West), so the deconvolution is ill-posed. No other death-and-presentation pairs exist in `~/Documents/Black_Death/Deaths/` (the raw and cleaned priest files hold none). The direct fit is uncertain: the bootstrap 90 % range is σ 0.59–1.20, scale 5.9–19 d. It applies to the 809 presentation-dated Priest deaths only.

## Rerun

From `projects/plague/data/`:

```
uv run --no-project --with pandas,h5py,scipy python build_court_roll_windows.py
uv run --no-project --with pandas,h5py,scipy python match_targets.py <world.h5>
uv run --no-project --with pandas,scipy python derive_lag_kernels.py
git status --short .   # no change to the committed Target files
```

On 2026-12-13 this reproduced `court-roll-windows.csv`, `court-roll-targets.csv` and `priest-death-targets.csv` byte for byte.
