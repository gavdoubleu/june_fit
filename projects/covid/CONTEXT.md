# COVID

JUNE2 fit of the 2020 GB COVID first wave to deaths and hospital admissions. Uses the fitter core's terms (see `../../CONTEXT.md`).

## Language

**Region**:
An XLGU of the GB world.
_Avoid_: XLGU (outside JUNE2-specific talk)

**Nation**:
A grouping of **Regions** (England, Scotland, Wales); the coarser geographic unit a **Target** is reported at.

**Infectiousness**:
A **Fit parameter**: the typical peak infectiousness of an infected person. It scales transmission in every venue and mode alike.
_Avoid_: transmissibility, beta

**Close-contact factor**:
How many times as infectious a physical contact is as an ordinary respiratory one. JUNE1 used 2. Because the share of contacts that are physical differs by venue (high in households, none on transport), it shifts transmission between venues rather than scaling it: not interchangeable with **Infectiousness**. Fixed, not fitted, in the first **Fit**.
_Avoid_: alpha, physical transmissibility, close-contact transmissibility

**Ignition offset**:
A **Fit parameter**: the number of days by which every Ignition (per-**Region** seeding event) is moved together, in whole days, with calendar-dated policies left in place. The run's start moves with it, staying two days before the earliest Ignition; the run's end does not.
_Avoid_: start date, day-0 shift, time shift

**Scoring window**:
The fixed calendar dates over which every **Target** is compared with the model, the same for every **Trial** whatever its **Ignition offset**. Model output outside it is not scored.
_Avoid_: fit window, fit period

## Relationships

- A **Nation** contains one or more **Regions**
- A death counts in the **Region** of the person's home (usual residence), wherever they died
