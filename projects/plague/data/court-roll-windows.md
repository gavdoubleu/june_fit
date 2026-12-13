# Court roll windows: rules and reasoning

Source: `~/Documents/Black_Death/Analyse_events/data/df_total_clean.csv` (437 entries, 92 manors). Decided in [Court roll windows and vague dates](https://github.com/gavdoubleu/june_fit/issues/42); applied to the full world in [Redo the plague Targets for the full world](https://github.com/gavdoubleu/june_fit/issues/57), then to the lay-subsidies world in [Redo the plague Targets for the lay-subsidies world](https://github.com/gavdoubleu/june_fit/issues/64).

## Rules

1. **Matching.** Each manor (`MDR_ID`, lat/lon) is matched to the nearest **Region** of the Medieval world within **3 km**; farther manors are dropped.
2. **Window.** An entry covers (previous exactly dated court of the same manor, this court]. With no previous court, the start is open: all simulated deaths up to the court.
3. **Kinds.** With μ = Tenant fraction × simulated deaths in the Region:
   - **Exact:** previous court ≤ **100 days** earlier and no vaguely dated court of the manor could fall between them. Scored by Poisson deviance on μ over the window.
   - **Interval:** a first court, or one after a gap > 100 days, exactly dated, not merged, and with no vaguely dated court of the manor that could fall in its window. The count covers deaths since some lost court L between the previous court and this one, so it is bracketed:
     - lower side −2 log P(Y ≥ y | μ_full), μ_full over the whole window;
     - upper side −2 log P(Y ≤ y | μ_taper), μ_taper = Tenant fraction × Σᵢ w(aᵢ) over the Region's simulated deaths in the window, aᵢ = court date − death time (days, aᵢ ≥ 0), with the **Lost-court taper** w(a) = 1 / (1 + exp((a − 21) / 5)): about 0.94 at 7 d, 0.80 at 14 d, 0.5 at 21 d, 0.20 at 28 d, 0.06 at 35 d.
     Too few deaths is judged over the whole window; too many only over the recent past. Deaths early in the window can only help.
   - **Lower bound only:** every other entry (vague dates, same-day merges, a vague court that could fall in the window). Scored by the lower side.
4. **Vague dates** (regnal year only, or one of several feasts): lower bound over the widest possible window. End = latest possible date; start = last exactly dated court before the earliest possible date. Regnal year E3 *n* runs 25 Jan (1326 + *n*) to 24 Jan (1327 + *n*). Vague courts never start another entry's window.
5. **Same-day courts** of one manor: merged into one entry, count = the largest, lower bound only (overlap of the lists unknown; the largest is always a valid bound).
6. **Missing count:** no entry, but an exactly dated court still starts the next window.
7. **Data cut-off:** an entry whose window ends after it is dropped. Cutting the window short is invalid: simulated deaths in a shorter window may fall below the recorded count.
8. **Zero-count lower-bound-only entries** are left out of the Targets: they always score 0 and would only pad the observation count. They still start windows. Zero-count interval entries are kept: their upper side is informative.
9. **Counts** are "Total Deaths" as transcribed (repeats already excluded); all document types kept. Damage level is ignored: a count left in by the transcriber is taken as usable.

## Why 100 days

![Gaps between consecutive dated courts](court-roll-gaps.png)

Gaps between consecutive exactly dated courts of the same manor, all manors (276 gaps; 22 same-day pairs excluded): mean 85 d, quartiles 28 / 56 / 106 d, 90th percentile 190 d. Two humps: 15–45 d (three-weekly courts) and 45–90 d (monthly to quarterly), then a sharp drop at 90 d and a flat tail. 100 d sits just past the drop and allows a week or two for a slipped quarterly court. A longer gap suggests a lost court, so the count is bracketed (interval kind) and not exact.

## Why the taper

A lost court could sit anywhere in a long gap, so only deaths shortly before the court are surely in its count. Gaps ≤ 14 d are 7 % of all gaps, ≤ 21 d 16 %, ≤ 28 d 27 %: a lost court within about three weeks is plausible, beyond about five weeks rare. The taper is smooth so the score is smooth in the Day-0 shift. The empirical gap survival function was rejected as w: surviving gaps are inflated by lost courts (w(90) ≈ 0.3 would charge deaths three months back).

## Lay-subsidies world result (cut-off 1350-01-30)

World: `~/Documents/MAY2/MAY/output/Medieval_lay_subsidies/world_state_medieval_with_fairs_full.h5` (20,733 Regions, 3.57 M people). Built by [match_targets.py](match_targets.py) (needs h5py), which reads the world-free windows in [court-roll-windows.csv](court-roll-windows.csv) and writes [court-roll-targets.csv](court-roll-targets.csv) and [priest-death-targets.csv](priest-death-targets.csv).

**Regions are matched by latitude and longitude, not by name.** Names are `S`/`R` + number now, not `TEMPnnnnnn`, and the world builder's `temp_to_s_lookup.csv` covers only 2,552 of the old ids (it misses 74 of the 91 manors' old Regions). Run on the 9 July world, the script gives exactly the earlier figures (310 Targets, 118 / 94 / 98, 83 Regions; 4,875 Priest deaths at 3,429 Regions).

Windows and kinds do not depend on the world, so the counts are unchanged:

| | Southwest | 9 July world | Lay-subsidies world |
|---|---|---|---|
| Manors with Targets | 6 | 84 (83 Regions) | 84 (**84 Regions**) |
| Targets | 17 | 310 | **310** |
| Exact / interval / lower bound only | 3 / 8 / 6 | 118 / 94 / 98 | 118 / 94 / 98 |
| Recorded deaths | 198 | 2,447 | 2,447 |

All 91 located manors match within 3 km; no manor gains or loses a match. Worst distance 0.05 km (1.53 km before): the new world has a settlement at each manor's site. Messing (0.90 km before), Lytham St Annes (1.53 km), Chilton and Clare Honour (0.17 km) now match a settlement on site, not a neighbour.

Of 437 entries, 127 are not Targets:

| Reason | Entries |
|---|---|
| Past the cut-off, exactly dated | 25 (10 with deaths) |
| Vague window ends past the cut-off | 7 (3 with deaths) |
| Zero-count lower bound only | 50 |
| Same-day merge | 22 |
| Missing count | 8 |
| No date at all | 7 |
| No location (`MDR_ID` "X") | 8 |

Reading of the rules where the southwest had no case:
- **No date at all** (not even a year): not a Target, but it counts as a vague court that could fall in any window of its manor, so that manor's other entries are lower bound only. Ignoring these courts instead gives 320 Targets (136 / 102 / 82).
- **`MDR_ID` "X"** (unidentified manors, all given one placeholder location) is dropped.
- Vague bounds narrower than the regnal year are used when the note gives them (Gressenhall "between March and July 1349"; Salkrikhall March 1349; Southwick Clement/Cletus).
- Two-digit and mistyped years are read from the regnal year: Holverston 19/05/46 = 1346, Beckham 8/9/1945 = 1345. The two "2003" dates are treated as vague.

### Priest deaths

4,902 records, all in the world. Dropped: 15 "collated by lapse" (marked only in the raw file `Black Death Predicted Death Dates 1st Pass 25 Feb 2026.csv`; matched by place name and institution date), 9 with institution before presentation, **3 past the cut-off** (latest 1350-05-11). Leaves **4,875 at 3,455 Regions** (3,429 on the 9 July world): 3,835 institution, 809 presentation, 231 recorded deaths. No record is before the run start. Each carries its reference date and type (presentation, else institution, else death).

Each record is matched to its nearest Region: median 0.09 km, 2 over 3 km (worst 3.34 km), none over 4 km. The file's `MBD_Temp_ID` (wrong for 122 kept records on the 9 July world, latitude and longitude swapped in the matching notebook) is not used, so that fix is done.

**The `priest` property does not change the match.** The world has 9,420 priests, exactly one in each of 9,420 Regions. Priest deaths stay scored against all simulated deaths in the Region:
- 3,026 of the 3,455 Priest-death Regions have a world priest; 429 (632 records) have none. Those Regions are small (median 94 people, against 160 for Regions with a priest), and the nearest Region with a priest is a median 1.2 km away (max 4.8 km).
- 832 Regions hold 2 to 11 records but one world priest, who can die once. In all, 1,261 Regions (2,681 records, 55 %) have more records than world priests, so scoring against simulated priest deaths would leave most records with nothing to match.
- `region_priests` is kept in the Target file in case a later Study wants it.

## Rules that do not hold beyond the southwest

Decided in [Court roll rules that break on the full world](https://github.com/gavdoubleu/june_fit/issues/60); see [court-roll-feasibility.md](court-roll-feasibility.md). In short: 1. Tenant fraction 0.18 kept; a manor's base grows to the nearest Regions only until population ≥ recorded deaths (today only Alciston); 2. pure leets, frankpledges, portmoots and views with 0 deaths are ignored entirely (no Target, no window start), with deaths kept; 3. transcribed dates taken as read (queries to the transcriber); 4. gone. Undated courts confirmed. The Targets above predate these decisions and still apply the old rules. Findings as re-checked on the lay-subsidies world:

1. **Tenant fraction against Region population. Worse on the new world.** Populations now vary between Regions (1,046 distinct values, against 78 when each county's Regions had near-uniform populations), but many manors match a small settlement. Recorded deaths in exactly dated courts up to the cut-off (same-day courts merged to the largest), against 0.18 × Region population: **16 of 91 manors need over 100 % mortality** (13 on the 9 July world; 12 at 0.25, 7 before). **16 single Targets** exceed 0.18 × population (8 before). Summed over all manors, recorded deaths are 46 % of 0.18 × population (48 % before), so the fraction is still not obviously wrong overall.

   | Manor | Region | Population (9 July) | Recorded deaths | Implied mortality at 0.18 (9 July) |
   |---|---|---|---|---|
   | Alciston | S020771 | 101 (187) | 109 | 600 % (324 %) |
   | Pleshey | S007228 | 39 (238) | 39 | 556 % (91 %) |
   | Standon | S009625 | 89 (201) | 72 | 449 % (199 %) |
   | Boxley | S010624 | 113 (207) | 85 | 418 % (228 %) |
   | Sutton | S000592 | 108 (401) | 77 | 396 % (107 %) |
   | Salkrikhall | S013723 | 108 (458) | 74 | 381 % (90 %) |
   | Waltham and Estr' apud Plushey | S007176 | 432 (238) | 256 | 329 % (598 %) |
   | Margaret Roding | S007272 | 72 (238) | 37 | 285 % (86 %) |
   | Tittenhanger | S009814 | 99 (201) | 37 | 208 % (102 %) |
   | Chilton | S019543 | 131 (290) | 47 | 199 % (90 %) |
   | Fingrith Hall | S007366 | 305 (238) | 86 | 157 % (201 %) |
   | Buggyng, Hulland | S004726 | 61 (254) | 16 | 146 % (35 %) |
   | Becham | S013388 | 118 (458) | 29 | 137 % (35 %) |
   | Welford | S002006 | 48 (196) | 11 | 127 % (31 %) |
   | Heacham | S013400 | 332 (458) | 74 | 124 % (90 %) |
   | Hunstanton | S013339 | 994 (458) | 188 | 105 % (228 %) |

   Gressenhall, Fernhill, Eling, Wymondham and Birdbrook are no longer over. No parameter set can meet these, so they push the fit towards maximum mortality. A manor's tenants likely lived across several settlements, so one settlement's population is too small a base.
2. **Document types.** Unchanged (world-free). 38 entries are leets, frankpledges or portmoots, only 5 of them with deaths; the transcriber notes "Deaths likely not covered in the jurisdiction" on Pershore's portmoots. As exact zeros, or merged with a same-day court, they distort. Dropping them gives 300 Targets (122 / 88 / 90).
3. **Dates against regnal years.** Unchanged (world-free). Several transcribed dates contradict the regnal year in the date text. Worst: Crowham "E3 23 Peter and Paul" is dated 29/06/1348 (17 deaths; E3 23 is 1349). Also Hillington (rows 138, 141), Crowham 377, Clare Honour 101, Brancaster 73, Aldham 308, Sevenhampton 275. Reading all eight by regnal year gives 309 Targets.
4. **Two rolls, one Region. Gone as a matching problem.** Chilton (S019543) and Clare Honour (S019542) now match separate Regions; no Region has two manors. An honour court still covers more than one manor, so Clare Honour's single settlement under-states its base (as in rule 1).

The 3 km matching rule, the 100-day threshold (set on all manors) and the cut-off all hold.
