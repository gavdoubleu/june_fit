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

## Relationships

- Each **Priest death** belongs to exactly one **Region**; a **Region** with no simulated deaths contributes nothing
- A **Court roll** entry belongs to one **Region** and covers one window

## Flagged ambiguities

- **Court rolls** with vague dates ("June 1349", "1349") — open: how to set their windows.
