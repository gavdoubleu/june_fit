# Court roll counts against Region population

**Applied** in [Apply the decided Court roll rules to the lay-subsidies Targets](https://github.com/gavdoubleu/june_fit/issues/67): 302 Targets (121 / 88 / 93) at 77 manors (now 287 scored at 76: the Evaluator leaves out windows outside [run start, Data cut-off], rules 7 and 12); see [court-roll-windows.md](court-roll-windows.md). Figures below are from the 310 Targets before the rules.

Part of [Court roll rules that break on the full world](https://github.com/gavdoubleu/june_fit/issues/60), rule 1. World: lay-subsidies (`world_state_medieval_with_fairs_full.h5`). Targets: [court-roll-targets.csv](court-roll-targets.csv), cut-off 1350-01-30. Recorded deaths per manor are summed over its Targets. Overlapping lower-bound windows make this a slight overcount.

## Decided so far

- **Tenant fraction 0.2** for every manor (was 0.18 when this was decided; [tenant-fraction.md](tenant-fraction.md)).
- **Criterion:** a manor is a problem only if its recorded deaths exceed the **whole** population of its base, not 0.2 × population.
- **Base growth (rule):** a manor's base is its matched Region plus the nearest Regions, added in order of distance until the base population ≥ the manor's recorded deaths. Today this touches only Alciston, which gains S020754 at 1.39 km (456 people, 24 %).
- Manors above 0.2 × population but within the whole population are kept as they are. No parameter set meets them (μ = 0.2 × simulated deaths), so they pull the fit towards higher mortality. This pull is accepted. Current Targets: 18 of 77 manors (20 at 0.18).

## Recorded deaths ÷ whole Region population

| Manor | Region | County | Population | Recorded deaths | Ratio |
|---|---|---|---|---|---|
| **Alciston** | S020771 | Sussex | 101 | 109 | **108 %** |
| Pleshey | S007228 | Essex | 39 | 39 | 100 % |
| Boxley | S010624 | Kent | 113 | 97 | 86 % |
| Standon | S009625 | Hertfordshire | 89 | 72 | 81 % |
| Salkrikhall | S013723 | Norfolk | 108 | 83 | 77 % |
| Sutton | S000592 | Lincolnshire | 108 | 77 | 71 % |
| Waltham and Estr' apud Plushey | S007176 | Essex | 432 | 256 | 59 % |
| Margaret Roding | S007272 | Essex | 72 | 39 | 54 % |
| Welford | S002006 | Berkshire | 48 | 26 | 54 % |

Only **Alciston** exceeds 100 %. No single Target exceeds its Region's population. Three of the nine are a cluster in Essex (Pleshey, Waltham, Margaret Roding, all within about 10 km). Counties come from the world's geography parents. The largest single Target is Pleshey's 1349-01-25 court: 34 deaths against a population of 39.

## Pooling nearby Regions (all manors)

The base becomes every Region within *r* km of the manor's matched Region. Manor counts were computed at 0.18 on the pre-rule Targets and not redone; the ratio column is rescaled exactly to 0.2.

| *r* | Manors over 100 % at 0.18 × population | Median base population | Σ recorded ÷ Σ (0.2 × population) |
|---|---|---|---|
| 0 | 19 | 242 | 0.45 |
| 1 km | 16 | 279 | 0.37 |
| 2 km | 10 | 629 | 0.21 |
| 3 km | 2 | 1,325 | 0.09 |
| 5 km | 0 | 3,376 | 0.04 |

A radius wide enough to make every manor reachable also drops the overall ratio to about 0.1. At that point 0.2 is too high for a pooled base, and the fit would be pushed towards low mortality. A general catchment would therefore also need the Tenant fraction re-deriving.

## Alciston

| Radius | Regions added | Pooled population | Recorded ÷ population | Mortality needed at 0.2 |
|---|---|---|---|---|
| 0 | S020771 | 101 | 108 % | 540 % |
| 1.39 km | S020754 (355) | 456 | 24 % | 120 % |
| 1.94 km | S020740 (110), S020739 (78) | 644 | 17 % | 85 % |
| 2.71 km | S020205 (48), S001082 (230) | 922 | 12 % | 59 % |

- Within 100 % of people: **1.39 km** (one neighbour).
- Reachable at 0.2: **≥ 1.94 km**.

For comparison, Pleshey reaches 407 people only at 2.75 km. At 3.29 km its ring takes in S007176, Waltham's Region, so catchments would begin to overlap.

## Alciston options (decided: B)


- **A.** A one-off 2 km catchment (644 people, reachable at 0.2).
- **B.** A general rule: grow each manor's base to the nearest Regions until population ≥ recorded deaths. Today this touches only Alciston (1.39 km, 456 people).
- **C.** Drop Alciston.



## Document types (rule 2, decided)

- **Mixed types** (Court with View, Court and leet, Frankpledge with court; 18 entries) are courts, unchanged.
- **Pure types** (Leet, Frankpledge, Portmoot, View with Frankpledge; 40 entries) **with 0 deaths** are ignored entirely: not Targets, and they neither start nor end any window. A zero there reflects the court's scope, not the absence of deaths.
- **Pure types with deaths > 0** (7 entries: Eling 19 and 1, Heacham 7, Gutesden 5, Becham 1, Sutton 1, Alciston 1) are kept as normal entries. A missing count counts as no deaths (Hunningford 192).

## Dates against regnal years (rule 3, decided)

Transcribed dates are taken as read, even where they contradict the regnal year in the date text (8 entries: Crowham 377, 380; Hillington 138, 141; Clare Honour 101; Brancaster 73; Aldham 308; Sevenhampton 275). The discrepancies are passed to the transcriber to check; a corrected source would be re-run through the Target build.

## Courts with no date (decided)

Confirmed: a court with no date at all (not even a year) is dropped as a Target. Because it could fall in any window of its manor, every other entry of that manor is lower bound only. Affects Chilton (45, 46), Wymondham (54), Bishops Tachbrook (82), Monkspath (85), Heacham (130) and Runton Haynes (214). Hunningford's undated leet (192) is now ignored under rule 2.
