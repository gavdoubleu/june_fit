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

**Venue beta**:
How readily one contact transmits in a given type of venue, relative to other types. Only the ratios between **Venue betas** carry meaning: their overall level is not separable from **Infectiousness**.
_Avoid_: beta (unqualified), transmission rate

**Non-residential factor**:
The multiplier on the **Venue beta** of every venue where people do not live (workplaces, schools, universities, leisure, transport, hospitals), except grocery, relative to those where they do (households, care homes, student dorms, boarding schools); 1 leaves the ratios as they are.
_Avoid_: non-household factor (care homes are residential), household ratio

**Grocery beta**:
The **Venue beta** of grocery shops relative to household. Separate from the **Non-residential factor** because grocery is the main non-residential venue that stays open in lockdown.
_Avoid_: shop factor, retail beta

**Close-contact factor**:
How many times as infectious a physical contact is as an ordinary respiratory one. JUNE1 used 2. Because the share of contacts that are physical differs by venue (high in households, none on transport), it shifts transmission between venues rather than scaling it: not interchangeable with **Infectiousness**. Fixed, not fitted, in the first **Fit**.
_Avoid_: alpha, physical transmissibility, close-contact transmissibility

**Behaviour factor**:
The multiplier on transmission in every venue, households included, once people change their behaviour in response to the epidemic; 1 means no change. It stands for everything the Policies leave out (hygiene, distancing, protective equipment, whole-household isolation), so it is an effective reduction, not a measure of caution in any one setting.
_Avoid_: lockdown beta, beta drop, compliance (that is how many people follow a Policy)

**Ignition offset**:
A **Fit parameter**: the number of days by which every Ignition (per-**Region** seeding event) is moved together, in whole days, with calendar-dated policies left in place. The run's start moves with it, staying two days before the earliest Ignition; the run's end does not.
_Avoid_: start date, day-0 shift, time shift

**Scoring window**:
The fixed calendar dates over which every **Target** is compared with the model, the same for every **Trial** whatever its **Ignition offset**. Model output outside it is not scored.
_Avoid_: fit window, fit period

**Household visit**:
Time a person spends in the home of someone they do not live with, at that person's invitation. Either a **Friend visit** or a **Family visit**; visiting a care home is neither.
_Avoid_: social visit, social encounter (meeting friends at a pub or cinema)

**Friend visit**:
A **Household visit** between friends, who are mostly close in age.

**Family visit**:
A **Household visit** between relatives who live apart, typically a generation or more apart in age.
_Avoid_: grandparent visit (only one kind)

## Relationships

- A **Nation** contains one or more **Regions**
- A death counts in the **Region** of the person's home (usual residence), wherever they died
