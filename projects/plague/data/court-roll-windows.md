# Court roll windows: rules and reasoning

Source: `~/Documents/Black_Death/Analyse_events/data/df_total_clean.csv` (437 entries, 92 manors). Decided in [Court roll windows and vague dates](https://github.com/gavdoubleu/june_fit/issues/42); applied to the full world in [Redo the plague Targets for the full world](https://github.com/gavdoubleu/june_fit/issues/57).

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

## Full-world result (cut-off 1350-01-30)

World: `world_state_medieval_with_fairs_full.h5` (19,710 Regions). Regions are matched by name, never by geo unit id. Table: [court-roll-targets-full-world.csv](court-roll-targets-full-world.csv). The same code run on the southwest world gives the earlier 17 Targets.

| | Southwest | Full world |
|---|---|---|
| Manors with Targets | 6 | 84 (83 Regions) |
| Targets | 17 | **310** |
| Exact / interval / lower bound only | 3 / 8 / 6 | 118 / 94 / 98 |
| Recorded deaths | 198 | 2,447 |

All 91 located manors match within 3 km (worst 1.53 km). Of 437 entries, 127 are not Targets:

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

4,902 records at 3,444 settlements, all in the world. Dropped: 15 "collated by lapse", 9 with institution before presentation, **3 past the cut-off** (latest 1350-05-11). Leaves **4,875 at 3,429 Regions**: 3,835 institution, 809 presentation, 231 recorded deaths. No record is before the run start.

The `MBD_Temp_ID` column is not the nearest settlement for 123 records: the matching notebook passes latitude and longitude to its distance function in swapped order. Target preparation must redo the match from latitude and longitude. Two records are then over 3 km away (worst 3.34 km). The notebook's 4 km cut is not affected.

## Rules that do not hold beyond the southwest

Open: decided in a follow-up ticket. The Targets above apply the rules unchanged.

1. **Tenant fraction against Region population.** World populations are near-uniform within a county (all 894 Regions of 458 people, for example), so a large manor gets an average population. At Tenant fraction 0.18, 12 of 91 manors have more recorded deaths than 0.18 × the whole Region's population, i.e. need over 100 % mortality (7 at 0.25):

   | Manor | Population | Recorded deaths, dated courts | Implied mortality at 0.18 |
   |---|---|---|---|
   | Waltham and Estr' apud Plushey | 238 | 256 | 598 % |
   | Alciston | 187 | 109 | 324 % |
   | Boxley | 207 | 85 | 228 % |
   | Hunstanton | 458 | 185 | 224 % |
   | Fingrith Hall | 238 | 86 | 201 % |
   | Standon | 201 | 72 | 199 % |
   | Eling | 121 | 34 | 156 % |
   | Gressenhall | 458 | 104 | 126 % |
   | Wymondham | 458 | 92 | 112 % |
   | Fernhill | 121 | 24 | 110 % |
   | Sutton | 401 | 77 | 107 % |
   | Birdbrook | 238 | 43 | 100 % |

   Eling and Fernhill were already so in the southwest; Southwick's vague lower bound (66 of 121 people) adds to it. Eight single Targets exceed 0.18 × population. No parameter set can meet these, so they push the fit towards maximum mortality. Summed over all 91 manors, recorded deaths are 44 % of 0.18 × population, so the fraction is not obviously wrong overall.
2. **Document types.** 38 entries are leets, frankpledges or portmoots, only 5 of them with deaths; the transcriber notes "Deaths likely not covered in the jurisdiction" on Pershore's portmoots. As exact zeros, or merged with a same-day court, they distort. Dropping them gives 300 Targets (122 / 88 / 90).
3. **Dates against regnal years.** Several transcribed dates contradict the regnal year in the date text. Worst: Crowham "E3 23 Peter and Paul" is dated 29/06/1348 (17 deaths; E3 23 is 1349). Also Hillington (rows 138, 141), Crowham 377, Clare Honour 101, Brancaster 73, Aldham 308, Sevenhampton 275. Reading all eight by regnal year gives 309 Targets.
4. **Two rolls, one Region.** Chilton and Clare Honour both match TEMP008018, so both are charged against the same simulated deaths. An honour court also covers more than one manor.

The 3 km matching rule, the 100-day threshold (set on all manors) and the cut-off all hold.
