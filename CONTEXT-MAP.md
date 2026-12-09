# Context Map

## Contexts

- [Fitter core](./CONTEXT.md) — project-agnostic fitter: Trials, Evaluators, the Trial database, the Study
- [Fake SEIR](./projects/seir/CONTEXT.md) — cheap stand-in model for developing and testing the fitter
- [Plague](./projects/plague/CONTEXT.md) — JUNE2 fit of the 1348–49 Black Death to priest deaths and court rolls
- [COVID](./projects/covid/CONTEXT.md) — JUNE2 fit of the 2020 GB first wave to deaths and admissions

## Relationships

- **Project → Fitter core**: each project supplies a Backend (fit.yaml, templates, run command, Evaluator) and its Data sources; it uses core terms (Target, Region, Data source, Share) and adds only its own
- **Fitter core → Project**: none; the core never imports or names project code, and reaches it only through a Backend's commands
- **Project ↔ Project**: independent; Plague and COVID share the JUNE2 model but not worlds, data or Evaluators
