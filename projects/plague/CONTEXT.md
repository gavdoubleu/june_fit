# Plague

JUNE2 fit of the 1348–49 Black Death in England to historical death records. Uses the fitter core's terms (see `../../CONTEXT.md`).

## Language

**Medieval world**:
The JUNE2 world of 14th-century England, with settlements (its smallest geo unit) as **Regions**.
_Avoid_: plague world, medieval sim

**Region**:
A settlement of the **Medieval world** (smallest geo unit, level `MBD_Temp_ID`), identified by its geo unit id.
_Avoid_: settlement (outside world-specific talk), geo unit, manor (a manor is the historical landholding whose court kept rolls, not a world unit)

**Priest deaths**:
A **Data source**: individual clergy death dates, each matched to its nearest settlement, scored by the likelihood of each recorded date given that settlement's simulated death times; priests whose settlement lies outside the **Medieval world** are not part of it.
_Avoid_: clergy data, bishops' registers (the archive, not the data)

**Court rolls**:
A **Data source**: death counts recorded at manor courts, each matched to the nearest **Region** within 3 km (rolls of manors farther away are not part of it) and scored against that manor's **Manor base**. A session that only kept the peace (leet, frankpledge, portmoot) is part of it only when it records deaths. Each entry covers the window since that manor's previous exactly dated court. An entry is exact when that previous court is at most 100 days earlier and no vaguely dated court of the manor could fall between them. A first court, or one after a longer gap, may follow a lost court: it is a lower bound over its whole window and capped above by the deaths weighted by the **Lost-court taper**. An entry dated only to a regnal year or to one of several feasts, or merged from courts held the same day, is a lower bound only, over its widest possible window.
_Avoid_: manor rolls, court data

**Manor base**:
The **Region**s whose simulated deaths a manor's **Court roll** is scored against: its matched **Region**, joined by the nearest others only until their population is at least the manor's recorded deaths.
_Avoid_: catchment

**Lost-court taper**:
The weight, falling smoothly from 1 to 0 with the time between a simulated death and a **Court roll**'s date, that a death was recorded at that court and not at an earlier one now lost; only recent deaths can make a court's count too low.
_Avoid_: kernel (that is the **Priest deaths** lag), 14-day window

**Tenant fraction**:
The fixed share of a **Manor base**'s simulated deaths that a **Court roll** would record, since rolls list landholding tenants, not every resident; set per fit, not fitted.
_Avoid_: pi, scaling factor

**Overall mortality rate**:
Simulated deaths divided by the population of the whole **Medieval world**, not only settlements with records; a single-rate **Target**.
_Avoid_: death rate, CFR

**Overall morbidity rate**:
Persons ever infected divided by the population of the whole **Medieval world**; a single-rate **Target**.
_Avoid_: attack rate, infection rate

**Rat-flea coupling**:
The two-way link between the rat/flea compartmental model and the human agent model; its internal rat/flea dynamics are fixed, only its coupling strengths may be **Fit parameters**.
_Avoid_: rat model, vector plugin

**Zoonotic fit**:
A plague **Fit** with human-to-human transmission (respiratory and human-ectoparasite) fixed at zero, so humans are infected only by rat fleas; infected humans still deposit plague into the rats. Plague enters only through a **Rat seed**, on a fitted **Rat seed day**; there is no human seed. Otherwise the same model as the main plague **Fit**, scored like a **Fit** with a **Seed offset**: no **Day-0 shift**.
_Avoid_: rat-only fit, no-H2H study (it is a **Fit**, not a **Study**)

**Anthroponotic fit**:
A plague **Fit** with the **Rat-flea coupling** fixed at zero both ways, so plague spreads only between people (respiratory and human-ectoparasite) and the rats play no part. Plague enters as infected people at Weymouth on a fitted **Seed offset**; a **Rat seed** could not reach people. Otherwise the same model as the main plague **Fit**, scored like a **Fit** with a **Seed offset**: no **Day-0 shift**. The counterpart of the **Zoonotic fit**; the **Seed offset** **Fit** allows both routes.
_Avoid_: human-only fit, no-rat study (it is a **Fit**, not a **Study**)

**Rat node**:
One place in the rat/flea network of the **Rat-flea coupling**, holding at most one venue of the **Medieval world**; nodes with no venue (open land) reach people only through dispersal to neighbouring nodes. However a run is split across cores, there is one rat network, and each **Rat node** with a venue is coupled to the people at that venue.
_Avoid_: cell, rat patch, compartmental node (JUNE2's code name)

**Day-0 shift**:
Whole days added to simulated times to place them on the calendar, chosen by the **Evaluator** per **Trial** to minimise its loss; not a **Fit parameter**, and the simulated seed date never moves.
_Avoid_: Seed offset (the fitted, re-run alternative), Ignition offset (COVID's), day0 offset, day_shift

**Seed offset**:
A **Fit parameter**: whole days after 1 June 1348 on which plague enters the **Medieval world**, as infected people at Weymouth; the rats then start plague-free and are infected only by people. The run itself still starts on 1 June, so the rats' seasons and starting numbers never move. It is the fitted, re-run alternative to the **Day-0 shift**; a **Fit** uses one or the other.
_Avoid_: start offset, start date (the run's, which is fixed), Ignition offset (COVID's per-Region term), day shift

**Rat seed**:
Plague put into chosen **Rat nodes** on one day of a run: at each, 10 infected rats (carrying the node's current susceptible-flea burden), 1 hosted and 10 free infectious fleas are added to what is there, taking nothing from other compartments. A **Fit** with a **Rat seed** has no human seed, and its rats start plague-free on the **Seasonal disease-free state** (Rats glossary) for 1 June, the run start.
_Avoid_: rat seed offset, seeded initial state (the plague-at-t=0 rat file), dated seed

**Rat seed day**:
A **Fit parameter**: whole days after 1 June 1348 on which the **Rat seed** lands. The run still starts on 1 June, so the rats' seasons never move. An alternative to the **Seed offset**; a **Fit** has one or the other.
_Avoid_: seed offset (the human seed's), rat seed date

**Background floor**:
The small, uniform share of each **Region**'s death-time density that does not depend on the simulation, so that a **Priest death** far from any simulated death, or in a **Region** with none, costs a large but finite amount.
_Avoid_: epsilon, contamination (in prose)

**Data cut-off**:
The last calendar date scored, so that every **Trial** of a **Fit** covers it: in a **Fit** with a **Day-0 shift**, the run end plus the most negative shift; in one with a **Seed offset** or a **Rat seed day**, the last simulated day (the day before the run end, which is fixed). **Priest deaths** and **Court roll** windows past it are left out of every score.
_Avoid_: end date (the run's), horizon

**Excluded county**:
A county of the **Medieval world** whose population is mostly guessed, so its death counts are not trusted: **Court roll**s matched to its **Region**s are left out of every score; set per fit. Its **Priest deaths** are still scored, as they measure timing, not the death level. Its people are still simulated and its deaths still count in the overall rates.
_Avoid_: dropped county, skipped county (that is the five lost to the old partitioner)

**Scoring window**:
The calendar dates whose **Priest deaths** and **Court roll** windows are scored, from its opening date to the **Data cut-off**, the same for every **Trial** of a **Fit**. In a **Fit** with a **Seed offset** or a **Rat seed day** it opens at the fixed run start, before the earliest seed, so a late seed pays for the deaths it misses rather than skipping them.
_Avoid_: run window, scoring period

**Evaluator input**:
The bare part of one **Trial**'s model output that the **Evaluator** scores from: the run's start date, the population of the **Medieval world**, the number of persons ever infected, and each death's time and home **Region**. Drawn from the run's events file, or from the **Trial summary** once that file is gone.
_Avoid_: slim output (that is JUNE2's events file), run summary

**Trial summary**:
What the **Cleanup** writes for a **Trial** so that it can be rescored once its events file is gone: its **Evaluator input** (death records only; infections kept only as a count), plus the total deaths, the **Overall mortality rate** and the **Overall morbidity rate**. It holds model output only: the **Fit parameter** values and seed stay with the fitter. A later **Rescore** can read nothing else, so an **Evaluator** that needs more than it holds can only score Trials that are run again.
_Avoid_: compact summary, kept output

## Relationships

- A **Trial summary** holds exactly one **Evaluator input**; a **Rescore** works only with an **Evaluator** that reads no more than that
- Each **Priest death** belongs to exactly one **Region**; a **Region** with no simulated deaths still scores its **Priest deaths**, at the **Background floor**
- A **Court roll** entry belongs to one **Manor base** (usually a single **Region**) and covers one window
- A **Rat seed** covers 4 **Rat nodes** at Weymouth: the old seed node and its 3 nearest neighbours; it lands on exactly one **Rat seed day**
