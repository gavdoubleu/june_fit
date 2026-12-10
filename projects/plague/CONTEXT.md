# Plague

JUNE2 fit of the 1348–49 Black Death in England to historical death records. Uses the fitter core's terms (see `../../CONTEXT.md`).

## Language

**Medieval world**:
The JUNE2 world of 14th-century England, with manors as **Regions**.
_Avoid_: plague world, medieval sim

**Region**:
A manor of the **Medieval world**, identified by its manor id.
_Avoid_: manor (outside world-specific talk), geo unit

**Priest deaths**:
A **Data source**: individual clergy death dates, each matched to its nearest manor, scored by how typical each date is of that manor's simulated death times.
_Avoid_: clergy data, bishops' registers (the archive, not the data)

**Court rolls**:
A **Data source**: death counts recorded at manor courts, each covering the window since that manor's previous court, some exact and some lower bounds.
_Avoid_: manor rolls, court data

**Overall mortality rate**:
Simulated deaths divided by the population of the whole **Medieval world**, not only manors with records; a single-rate **Target**.
_Avoid_: death rate, CFR

**Overall morbidity rate**:
Persons ever infected divided by the population of the whole **Medieval world**; a single-rate **Target**.
_Avoid_: attack rate, infection rate

**Rat-flea coupling**:
The two-way link between the rat/flea compartmental model and the human agent model; its internal rat/flea dynamics are fixed, only its coupling strengths may be **Fit parameters**.
_Avoid_: rat model, vector plugin

**Day-0 shift**:
Whole days added to simulated times to place them on the calendar, chosen by the **Evaluator** per **Trial** to minimise its loss; not a **Fit parameter**, and the simulated seed date never moves.
_Avoid_: Ignition offset (the core's fitted, re-run alternative), day0 offset

**Data cut-off**:
The last calendar date every **Day-0 shift** in range can cover (run end plus the most negative shift); **Priest deaths** and **Court roll** windows past it are left out of every score.
_Avoid_: end date (the run's), horizon

## Relationships

- Each **Priest death** belongs to exactly one **Region**; a **Region** with no simulated deaths contributes nothing
- A **Court roll** entry belongs to one **Region** and covers one window

## Flagged ambiguities

- **Court rolls** with vague dates ("June 1349", "1349") — open: how to set their windows.
