# Fake SEIR

A cheap, seeded stand-in for JUNE2 used to develop and test the fitter, including the recovery test. Uses the fitter core's terms (see `../../CONTEXT.md`).

## Language

**Fake SEIR backend**:
A cheap, stochastic, seeded compartmental model that stands in for JUNE2 while developing and testing the fitter.
_Avoid_: toy model, mock, SEIR sim

**Truth parameters**:
The known **Fit parameter** values the **Fake SEIR backend** is run at, with a different seed from the fit, to make synthetic **Targets**; a fit passes the recovery test if it finds them again.
_Avoid_: true values, ground truth (unqualified)

**Population size**:
The setting for how noisy the **Fake SEIR backend** is; larger means closer to deterministic.

**Nation**:
A grouping of **Regions**; the coarser geographic unit a **Target** is reported at.

## Relationships

- The **Fake SEIR backend** has 4 **Regions** in 2 **Nations**
- Synthetic **Targets** come from one run at the **Truth parameters**
