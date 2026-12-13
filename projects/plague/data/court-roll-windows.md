# Court roll windows: rules and reasoning

Source: [raw/df_total_clean.csv](raw/df_total_clean.csv) (437 entries, 92 manors), the in-project copy of `~/Documents/Black_Death/Analyse_events/data/df_total_clean.csv`; provenance in [raw/README.md](raw/README.md). Decided in [Court roll windows and vague dates](https://github.com/gavdoubleu/june_fit/issues/42); applied to the full world in [Redo the plague Targets for the full world](https://github.com/gavdoubleu/june_fit/issues/57), then to the lay-subsidies world in [Redo the plague Targets for the lay-subsidies world](https://github.com/gavdoubleu/june_fit/issues/64). Rules 1 and 9 amended, 10 and 11 added, in [Court roll rules that break on the full world](https://github.com/gavdoubleu/june_fit/issues/60) ([court-roll-feasibility.md](court-roll-feasibility.md)) and applied in [Apply the decided Court roll rules to the lay-subsidies Targets](https://github.com/gavdoubleu/june_fit/issues/67).

## Rules

1. **Matching.** Each manor (`MDR_ID`, lat/lon) is matched to the nearest **Region** of the Medieval world within **3 km**; farther manors are dropped. Its **Manor base** is the matched Region plus the nearest other Regions (by distance from the matched Region), added until the base population ≥ the manor's recorded deaths (summed over its Targets). μ below uses the base.
2. **Window.** An entry covers (previous exactly dated court of the same manor, this court]. With no previous court, the start is open: all simulated deaths up to the court.
3. **Kinds.** With μ = Tenant fraction × simulated deaths in the Manor base:
   - **Exact:** previous court ≤ **100 days** earlier and no vaguely dated court of the manor could fall between them. Scored by Poisson deviance on μ over the window.
   - **Interval:** a first court, or one after a gap > 100 days, exactly dated, not merged, and with no vaguely dated court of the manor that could fall in its window. The count covers deaths since some lost court L between the previous court and this one, so it is bracketed:
     - lower side −2 log P(Y ≥ y | μ_full), μ_full over the whole window;
     - upper side −2 log P(Y ≤ y | μ_taper), μ_taper = Tenant fraction × Σᵢ w(aᵢ) over the Manor base's simulated deaths in the window, aᵢ = court date − death time (days, aᵢ ≥ 0), with the **Lost-court taper** w(a) = 1 / (1 + exp((a − 21) / 5)): about 0.94 at 7 d, 0.80 at 14 d, 0.5 at 21 d, 0.20 at 28 d, 0.06 at 35 d.
     Too few deaths is judged over the whole window; too many only over the recent past. Deaths early in the window can only help.
   - **Lower bound only:** every other entry (vague dates, same-day merges, a vague court that could fall in the window). Scored by the lower side.
4. **Vague dates** (regnal year only, or one of several feasts): lower bound over the widest possible window. End = latest possible date; start = last exactly dated court before the earliest possible date. Regnal year E3 *n* runs 25 Jan (1326 + *n*) to 24 Jan (1327 + *n*). Vague courts never start another entry's window.
5. **Same-day courts** of one manor: merged into one entry, count = the largest, lower bound only (overlap of the lists unknown; the largest is always a valid bound).
6. **Missing count:** no entry, but an exactly dated court still starts the next window.
7. **Data cut-off:** an entry whose window ends after it stays in the Target files, and the Evaluator leaves it out at scoring, using the Data cut-off on the evaluate command (cost method requirement 21). Cutting the window short is invalid: simulated deaths in a shorter window may fall below the recorded count.
8. **Zero-count lower-bound-only entries** are left out of the Targets: they always score 0 and would only pad the observation count. They still start windows. Zero-count interval entries are kept: their upper side is informative.
9. **Counts** are "Total Deaths" as transcribed (repeats already excluded). Damage level is ignored: a count left in by the transcriber is taken as usable. Transcribed dates are taken as read, even where they contradict the regnal year in the date text (queries passed to the transcriber).
10. **Document types.** Pure leets, frankpledges, portmoots and views with frankpledge with no deaths (0 or missing) are ignored entirely: no Target, and they neither start nor end a window. A zero there reflects the court's scope. With deaths > 0 they are normal entries. Mixed types (court with view, court and leet, frankpledge with court) are courts.
11. **No date at all** (not even a year): not a Target, but it could fall in any window of its manor, so every other entry of that manor is lower bound only.
12. **Run start:** an entry whose window ends before the run start also stays in the Target files, and the Evaluator leaves it out at scoring, using the run's `start_date` (cost method requirement 21). Both ends of the window are then handled in one place, and changing the run start or the cut-off needs no rebuild. No simulated death can reach them for shifts ≥ 0, so they would only add a fixed floor penalty and pull the shift towards −30. Their counts also come before the plague arrived. On the run start 1348-06-01 this leaves out 15 Targets (28 recorded deaths: 11 interval, 1 exact, 3 lower bound), from Beckham's 1345-09-08 to Brancaster's 1348-05-29; the largest is Tottenham's 7 deaths to 1348-05-04. South Hanning then has no scored Target. Windows that start before the run start but end after it are scored.

## Why 100 days

![Gaps between consecutive dated courts](court-roll-gaps.png)

Gaps between consecutive exactly dated courts of the same manor, all manors (276 gaps; 22 same-day pairs excluded): mean 85 d, quartiles 28 / 56 / 106 d, 90th percentile 190 d. Two humps: 15–45 d (three-weekly courts) and 45–90 d (monthly to quarterly), then a sharp drop at 90 d and a flat tail. 100 d sits just past the drop and allows a week or two for a slipped quarterly court. A longer gap suggests a lost court, so the count is bracketed (interval kind) and not exact.

## Why the taper

A lost court could sit anywhere in a long gap, so only deaths shortly before the court are surely in its count. Gaps ≤ 14 d are 7 % of all gaps, ≤ 21 d 16 %, ≤ 28 d 27 %: a lost court within about three weeks is plausible, beyond about five weeks rare. The taper is smooth so the score is smooth in the Day-0 shift. The empirical gap survival function was rejected as w: surviving gaps are inflated by lost courts (w(90) ≈ 0.3 would charge deaths three months back).

## Lay-subsidies world result (scored: run start 1348-06-01, cut-off 1350-01-30)

World: `~/Documents/MAY2/MAY/output/Medieval_lay_subsidies/world_state_medieval_with_fairs_full.h5` (20,733 Regions, 3.57 M people). [build_court_roll_windows.py](build_court_roll_windows.py) (needs pandas) builds the world-free windows [court-roll-windows.csv](court-roll-windows.csv) from `raw/df_total_clean.csv`; `source_rows` gives each entry's source rows. [match_targets.py](match_targets.py) (needs h5py, scipy) matches them to the world and writes [court-roll-targets.csv](court-roll-targets.csv) (one row per Target, with `region_names` (";"-joined, matched Region first), `base_population`, `base_radius_km`) and [priest-death-targets.csv](priest-death-targets.csv). With `--old-rules` (rule 10 off) the builder reproduced the previous 310 windows exactly; now that the files keep dates outside the scored window, it gives 336.

**Regions are matched by latitude and longitude, not by name.** Names are `S`/`R` + number now, not `TEMPnnnnnn`, and the world builder's `temp_to_s_lookup.csv` covers only 2,552 of the old ids (it misses 74 of the 91 manors' old Regions).

| | Southwest | 9 July world | Lay-subsidies, old rules | Lay-subsidies, rules 1–11 | Lay-subsidies, rules 1–12: in file | scored |
|---|---|---|---|---|---|---|
| Manors with Targets | 6 | 84 (83 Regions) | 84 (84 Regions) | 77 (78 Regions) | 77 | **76 (77 Regions)** |
| Targets | 17 | 310 | 310 | 302 | 327 | **287** |
| Exact / interval / lower bound only | 3 / 8 / 6 | 118 / 94 / 98 | 118 / 94 / 98 | 121 / 88 / 93 | 126 / 100 / 101 | **120 / 77 / 90** |
| Recorded deaths | 198 | 2,447 | 2,447 | 2,447 | 2,494 | **2,419** |

All 91 located manors match within 3 km (worst 0.05 km): the new world has a settlement at each manor's site.

What rules 1 and 10 changed:
- **Manor base:** only Alciston grows: S020771 (101) + S020754 at 1.39 km (355) = 456 people against 109 recorded deaths. Every other base is its matched Region. No single Target exceeds its base's population; the highest manor is Pleshey (39 deaths, 39 people).
- **Document types:** 40 entries are pure types; 7 have deaths (Eling 19 and 1, Heacham 7, Gutesden 5 (no location), Becham 1, Sutton 1, Alciston 1). Of the 33 without, 28 belong to located manors and are now ignored. 9 manors lose all their Targets (Warboys, Wistow, Over, erton, Borwell and four Finchingfield leet townships: each had only a zero-count leet as an interval Target). Thursfield and Houghton gain one (a 0-death court no longer merged with a same-day leet, so now an interval Target). Brancaster's 1348-06-29 and 1349-06-29 courts, Shitlyngton's, Alciston's and Wartling's 1349-04-23 courts and Birdbrook's 1349-07-20 court are no longer merged with a leet or frankpledge, so they become exact or interval. Aldham's and Pershore's windows lengthen, since their frankpledge and portmoots no longer start windows. Aldham and Wartling each lose a zero-count frankpledge Target.

Of 437 entries, 335 make up the 327 Targets in the file (7 Targets merge 15 same-day entries). The other 102:

| Reason | Entries |
|---|---|
| Zero-count lower bound only (rule 8) | 52 |
| Pure type with no deaths (rule 10) | 28 |
| No location (`MDR_ID` "X") | 8 |
| No date at all (rule 11) | 7 |
| Missing count | 7 |

The Evaluator leaves out 40 of the 327 at scoring: 25 ending past the cut-off (rule 7; 5 exact, 12 interval, 8 lower bound) and 15 ending before the run start (rule 12).

Undated courts: Chilton (45, 46), Wymondham (54), Bishops Tachbrook (82), Monkspath (85), Heacham (130), Runton Haynes (214). Ignoring them instead would give more exact and interval Targets.

Reading of the rules where the southwest had no case:
- **`MDR_ID` "X"** (unidentified manors, all given one placeholder location) is dropped.
- Vague bounds narrower than the regnal year are used when the note gives them (Gressenhall "between March and July 1349"; Salkrikhall March 1349; Schene/Richmond "between Feb and July E3 23"; Southwick Clement/Cletus). Barnham's row 23 ("no date … except 23") is read as E3 23. Other feast lists (Schene/Richmond row 210) use the whole regnal year.
- A year with no regnal year (Chilton row 42, Holkham) is the calendar year; Holkham "1348-50" is 1348 to 1350.
- Two-digit and mistyped years are read from the regnal year: Holverston 19/05/46 = 1346, Beckham 8/9/1945 = 1345. The two "2003" dates are treated as vague (their regnal year).

### Priest deaths

4,902 records, all in the world. Dropped: 15 "collated by lapse" (marked only in the raw file `Black Death Predicted Death Dates 1st Pass 25 Feb 2026.csv`; matched by place name, presentation date and institution date; raw dates parsed as dd/mm/yy, dd/mm/yyyy or ISO; the script stops if a lapse record has no cleaned match or shares its key with a non-lapse record), 9 with institution before presentation, any with no presentation, institution or death date (none at present). Leaves 4,878 in the file; the Evaluator leaves out **3 past the cut-off** (latest 1350-05-11) at scoring, so **4,875 at 3,455 Regions** are scored (3,429 on the 9 July world): 3,835 institution, 809 presentation, 231 recorded deaths. No record is before the run start. Each carries its reference date and type (presentation, else institution, else death).

Each record is matched to its nearest Region: median 0.09 km, 2 over 3 km (worst 3.34 km), none over 4 km. The file's `MBD_Temp_ID` (wrong for 122 kept records on the 9 July world, latitude and longitude swapped in the matching notebook) is not used, so that fix is done.

**The `priest` property does not change the match.** The world has 9,420 priests, exactly one in each of 9,420 Regions. Priest deaths stay scored against all simulated deaths in the Region:
- 3,026 of the 3,455 Priest-death Regions have a world priest; 429 (632 records) have none. Those Regions are small (median 94 people, against 160 for Regions with a priest), and the nearest Region with a priest is a median 1.2 km away (max 4.8 km).
- 832 Regions hold 2 to 11 records but one world priest, who can die once. In all, 1,261 Regions (2,681 records, 55 %) have more records than world priests, so scoring against simulated priest deaths would leave most records with nothing to match.
- `region_priests` is kept in the Target file in case a later Study wants it.

## Rules that did not hold beyond the southwest

Found in [Redo the plague Targets for the full world](https://github.com/gavdoubleu/june_fit/issues/57), decided in [Court roll rules that break on the full world](https://github.com/gavdoubleu/june_fit/issues/60) ([court-roll-feasibility.md](court-roll-feasibility.md)) and now applied above:

1. **Tenant fraction against Region population:** 0.2 (was 0.18; [tenant-fraction.md](tenant-fraction.md)); the base grows only until population ≥ recorded deaths (rule 1). Manors above 0.2 × base population stay (18 of 77; summed over all manors, recorded deaths are 53 % of 0.2 × base population) and pull the fit towards higher mortality; accepted.
2. **Document types:** rule 10.
3. **Dates against regnal years:** taken as read (rule 9). The 8 entries (Crowham 377, 380; Hillington 138, 141; Clare Honour 101; Brancaster 73; Aldham 308; Sevenhampton 275) are with the transcriber; a corrected source is re-run through both scripts.
4. **Two rolls, one Region:** gone on the lay-subsidies world (Chilton and Clare Honour match separate Regions).

The 3 km matching rule, the 100-day threshold (set on all manors) and the cut-off all hold.
