# june_fit

Fits a handful of marked parameters of an opaque simulation model (JUNE2, or a stand-in) so its output matches real-world epidemic data.

## Language

**Backend**:
A model plus its run command, config templates and evaluator, interchangeable from the fitter's point of view.
_Avoid_: engine, simulator (when meaning the pluggable unit)

**Fake SEIR backend**:
A cheap, stochastic, seeded compartmental model that stands in for JUNE2 while developing and testing the fitter.
_Avoid_: toy model, mock, SEIR sim

**Truth parameters**:
The known **Fit parameter** values the **Fake SEIR backend** is run at, with a different seed from the fit, to make synthetic **Targets**; a fit passes the recovery test if it finds them again.
_Avoid_: true values, ground truth (unqualified)

**Population size** (of the **Fake SEIR backend**):
The knob setting how noisy the **Fake SEIR backend** is; larger means closer to deterministic.

**Fit parameter**:
A named model input the fitter varies within bounds, marked by a placeholder in the config templates.
_Avoid_: free parameter, knob, variable

**Linked parameter**:
A config value computed by arithmetic from a **Fit parameter** in the template (e.g. `0.8 * beta`), never fitted itself.
_Avoid_: derived parameter, tied parameter

**Region**:
The finest geographic unit a target is reported at; XLGU in JUNE2.
_Avoid_: area, locality, XLGU (outside JUNE2-specific talk)

**Target**:
A real-world daily series (e.g. deaths in one **Region**, admissions in one **Nation**) that a model output series is compared against in the loss.
_Avoid_: observable, data series, objective

**Data source**:
A family of **Targets** from one kind of real-world data (e.g. deaths, hospital admissions), with its own likelihood, normalised before combining.
_Avoid_: target type, dataset

**Share**:
The fraction of the total loss a **Data source** is given; shares sum to 1 and are set per fit.
_Avoid_: weight (a weight is the raw multiplier a share is turned into)

**Ignition offset**:
A **Fit parameter** of the JUNE2 COVID fit: the number of days by which every Ignition (per-**Region** seeding event) is moved together, in whole days, with calendar-dated policies left in place. The run's start moves with it, staying two days before the earliest Ignition.
_Avoid_: start date, day-0 shift, time shift

**Nation**:
A grouping of **Regions**; the coarser geographic unit a target is reported at.

**Trial**:
One evaluation of the model at one set of **Fit parameter** values: rendered configs, a run, and a scored result, kept in its own **Trial dir**.
_Avoid_: run (a trial contains a run), job (a SLURM job executes a trial), sample

**Trial dir**:
The on-disk half of a **Trial**: its rendered configs, manifest, job script, job logs, exit codes and result, laid out the same way whatever the execution backend.
_Avoid_: run dir, job dir, output dir

**Replay**:
Re-rendering a recorded **Trial**'s configs, with its **Fit parameter** values, seed and trial id, outside the fit; refused if the fit spec has changed since the **Trial** ran.
_Avoid_: re-render, rerun (a **Retry** reruns; a **Replay** only renders)

**Trial database**:
The fitter's authoritative record of every **Trial**: its parameter values, status, loss and provenance.
_Avoid_: study (the **Study** is a derived copy)

**Status snapshot**:
A read-only copy of the **Trial database**, plus the fitter's start time and failure streak, published by the running fitter (`status.json`) so that `status` and `best` work while the fitter holds the database exclusively.
_Avoid_: cache, status file

**Study**:
The minimiser's memory of past **Trials**, used only to propose new ones; rebuildable from the **Trial database**.
_Avoid_: trial database, fit history

**Infrastructure failure**:
A **Trial** that failed for reasons unrelated to its parameter values (node loss, pre-emption, submission error); retried.
_Avoid_: crash, error (unqualified)

**Model failure**:
A **Trial** that failed because of the model, its configs or its parameter values (crash, bad result, non-finite loss); never retried.
_Avoid_: crash, error (unqualified)

**Timeout failure**:
A **Trial** whose job hit its time limit, which could be the infrastructure's fault or its **Fit parameter** values'; retried once, and a second timeout in the same retry chain is recorded as a **Model failure**.
_Avoid_: walltime, timeout (unqualified)

**Retry**:
A new **Trial** with the same **Fit parameter** values as a failed one, linked back to it; a chain of **Retries** leads back to one original **Trial**.
_Avoid_: rerun, resubmission

**Evaluator**:
The part of a **Backend** that scores a **Trial**: its evaluate command, with run_var values filled in, plus the script it runs. It reads the model's output and writes a loss where it is told, so the same **Trial** can be scored by more than one.
_Avoid_: loss function (the loss is what it computes), scorer, evaluate script (the script is part of it)

**Evaluator id**:
Identifies the **Evaluator** that produced a score: its evaluate command, with the run_var values it uses filled in, plus the bytes of its script. Changing any of these gives a new id; changing the contents of data files it reads does not.
_Avoid_: evaluator version, loss version

**Rescore**:
Scoring complete **Trials** with the current evaluator, without rerunning the model: each adds a score under the current **Evaluator id**, never a **Trial**. A **Trial** whose rescore failed or was interrupted is rescored from scratch by the next rescore; nothing from the earlier attempt is reused.
_Avoid_: retry (a **Retry** is a new **Trial**), re-evaluate, re-run

## Relationships

- The fitter drives exactly one **Backend** per fit
- The **Fake SEIR backend** is one **Backend**; JUNE2 is another
- A **Data source** holds one or more **Targets**; the loss is the **Share**-weighted sum of each **Data source**'s normalised likelihood
- A **Nation** contains one or more **Regions**; the **Fake SEIR backend** has 4 **Regions** in 2 **Nations**
- A failed **Trial** is an **Infrastructure failure**, a **Timeout failure** or a **Model failure**; only the first two get a **Retry**
- Each **Trial** that got as far as rendering has exactly one **Trial dir**; a **Trial** whose configs failed to render has none
- A **Backend** has exactly one **Evaluator** at a time; changing it gives a new **Evaluator id**
- A complete **Trial** has at most one score per **Evaluator id**; a **Rescore** adds one, never replaces one
- A score is kept under the **Evaluator id** of the **Evaluator** that actually ran at its evaluate step, not the one the fit or **Rescore** started with
- A fit or **Rescore** stops when its **Evaluator** changes under it; its running **Trials** are still collected
- A **Retry** of the first **Trial** counts as the first **Trial** when deciding whether the setup is broken

## Flagged ambiguities
