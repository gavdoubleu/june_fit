# Court roll windows: rules and reasoning

Source: `~/Documents/Black_Death/Analyse_events/data/df_total_clean.csv` (437 entries, 92 manors). Decided in [Court roll windows and vague dates](https://github.com/gavdoubleu/june_fit/issues/42).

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

The in-world manors have sparse surviving rolls: 10 gaps, median 182 d.

## In-world result (cut-off 1350-01-30)

6 manors match at 0 km; the next, Welford, is 7.7 km away and is dropped. 19 entries → 2 dropped at the cut-off → **17 Targets** (3 exact, 8 interval, 6 lower bound only), 198 recorded deaths.

| Region | Window (start excl., end incl.) | Deaths | Kind | Note |
|---|---|---|---|---|
| Eling | open → 1348-10-28 | 1 | lower | first court; vague E3 22 court could precede it |
| Eling | open → 1349-01-24 | 12 | lower | vague: E3 22 |
| Eling | 1348-10-28 → 1349-05-01 | 19 | lower | gap 185 d; same-day merge (10, 19) |
| Eling | 1349-05-01 → 1349-08-24 | 14 | lower | gap 115 d; vague E3 23 court could fall inside |
| Eling | 1348-10-28 → 1350-01-24 | 29 | lower | vague: E3 23 |
| Fernhill | open → 1349-11-20 | 24 | interval | first court; "xxiij et xxvj" grouped |
| Gussage All Saints | open → 1349-07-25 | 3 | interval | first court; 18 more marked as repeats |
| Gussage All Saints | 1349-07-25 → 1349-08-01 | 0 | exact | gap 7 d |
| Gussage All Saints | 1349-08-01 → 1349-11-01 | 0 | exact | gap 92 d |
| Moundsmere | open → 1348-07-25 | 0 | interval | first court |
| Moundsmere | 1348-07-25 → 1349-08-15 | 9 | interval | gap 386 d |
| Moundsmere | 1349-08-15 → 1349-10-18 | 8 | exact | gap 64 d |
| Sevenhampton | open → 1349-07-03 | 0 | interval | first court |
| Southwick | open → 1348-05-06 | 0 | interval | first court |
| Southwick | 1348-05-06 → 1348-11-25 | 0 | interval | gap 203 d |
| Southwick | 1348-11-25 → 1349-06-09 | 13 | interval | gap 196 d |
| Southwick | 1349-06-09 → 1349-11-23 | 66 | lower | vague: Clement (23 Nov) or Cletus (12 Jul) |

Dropped past the cut-off: Moundsmere 1350-04-15 and Southwick 1350-06-15 (both 0).

Earlier estimates of "~34 entries at ~11 manors" used a longitude-only rule that let in Midlands manors north of the world (latitude max 51.70).
