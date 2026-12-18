# june_fit

Fits a handful of marked parameters of an opaque simulation model so its output matches real-world epidemic data. This is the project-agnostic fitter core; each **Project** has its own context (see `CONTEXT-MAP.md`).

## Language

**Project**:
One application of the fitter (e.g. the plague fit), with its own world, **Backend**, **Data sources** and glossary, kept under `projects/` outside the fitter core.
_Avoid_: study, case study (the **Study** is the minimiser's memory), example

**Backend**:
A model plus its run command, config templates and evaluator, and optionally a **Cleanup**; interchangeable from the fitter's point of view.
_Avoid_: engine, simulator (when meaning the pluggable unit)

**Fit parameter**:
A named model input the fitter varies within bounds, marked by a placeholder in the config templates.
_Avoid_: free parameter, knob, variable

**Linked parameter**:
A config value computed by arithmetic from a **Fit parameter** in the template (e.g. `0.8 * beta`), never fitted itself.
_Avoid_: derived parameter, tied parameter

**Region**:
The finest geographic unit a **Target** is reported at; each **Project** says what that is.
_Avoid_: area, locality

**Target**:
Real-world data a model output is compared against in the loss: a daily series, a set of dated events, a count over a window, or a single rate.
_Avoid_: observable, data series, objective

**Data source**:
A set of real-world data scored as one unit, with its own likelihood, normalised before combining and given a **Share**: one kind of data (e.g. deaths, hospital admissions), or one kind in one place (e.g. London deaths). It holds one or more **Targets**.
_Avoid_: target type, dataset

**Share**:
The fraction of the total loss a **Data source** is given; shares sum to 1 and are set per fit.
_Avoid_: weight (a weight is the raw multiplier a share is turned into)

**Fit**:
One fitting problem: a fit spec (its **Fit parameters**, templates, run command and run_vars) and the **Trial database** it owns. A **Project** may have several **Fits**, e.g. differing in which model inputs are fitted and which are fixed; each holds one or more **Studies**.
_Avoid_: study (a **Study** lives inside a **Fit**), experiment, run

**Trial**:
One evaluation of the model at one set of **Fit parameter** values: rendered configs, a run, and a scored result, kept in its own **Trial dir**.
_Avoid_: run (a trial contains a run), job (a SLURM job executes a trial), sample

**Trial dir**:
The on-disk half of a **Trial**: its rendered configs, manifest, job script, job logs, exit codes and result, laid out the same way whatever the execution backend.
_Avoid_: run dir, job dir, output dir

**Cleanup**:
An optional last step of a **Trial**'s job. It runs only after the run and evaluate steps have both succeeded, and it does whatever the **Project** chooses with the model output in the **Trial dir**: summarise it, compress it, delete it, or a mix of these. It never touches the fitter's own files there (rendered configs, manifest, result, exit codes, job script, logs, rescores). A **Rescore** never runs it. A failed **Cleanup** is warned about and leaves the output in place; it never fails the **Trial**.
_Avoid_: teardown, post-processing, purge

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
The minimiser's memory of past **Trials**, used only to propose new ones; rebuildable from the **Trial database**, plus that of any other **Fit** that seeded it. A **Trial database** holds one or more; the last started is the current **Study**, which `fit` resumes and whose **Trials** count towards `n_trials`. `fit --new-study` starts the next (`<name>-2`, `<name>-3`…), opening with its own smoke run.
_Avoid_: trial database, fit history

**Seeded Trial**:
A complete **Trial** of an earlier **Study**, of this **Fit** or another, given to a new **Study** as a known loss. It must be within the current bounds, be scored under the current **Evaluator id**, and describe the same model run under the current spec: the same spec hash, a `--seed-from` spec differing only in bounds, or one lacking some **Fit parameters**, whose value in its **Trials** is stated with `--seed-at` and checked against the configs they ran. Not a **Trial** of the new **Study**: no row, never counted towards `n_trials`.
_Avoid_: warm start, prior Trial

**Infrastructure failure**:
A **Trial** that failed for reasons unrelated to its parameter values (node loss, pre-emption, submission error); retried.
_Avoid_: crash, error (unqualified)

**Model failure**:
A **Trial** that failed because of the model, its configs or its parameter values (crash, bad result, non-finite loss); never retried.
_Avoid_: crash, error (unqualified)

**Resource-limit failure**:
A **Trial** whose job hit its time or memory limit, which could be the infrastructure's fault (settings too tight, a crowded node) or its **Fit parameter** values'; retried once, and a second resource-limit failure in the same retry chain is recorded as a **Model failure**.
_Avoid_: timeout failure (it now covers memory too), walltime, OOM (unqualified)

**Command outage**:
A run of consecutive failures of one SLURM command the fitter polls with (sacct, or squeue); warned about after a while, and the fit stops if it lasts long enough. It ends when the command answers. Not a failed **Trial**: the jobs may be running fine.
_Avoid_: failure streak (that is consecutive failed **Trials**), SLURM down (unqualified)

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
- A **Project** supplies one or more **Backends** and **Data sources**; the fitter core knows nothing project-specific
- A **Data source** holds one or more **Targets**; the loss is the **Share**-weighted sum of each **Data source**'s normalised likelihood
- A failed **Trial** is an **Infrastructure failure**, a **Resource-limit failure** or a **Model failure**; only the first two get a **Retry**
- A **Trial** whose job script recorded run and evaluate both succeeding is never failed by how its job ended afterwards (a limit, a lost node, a pre-emption, a cancel or a failed **Cleanup**); its result still has to read as valid
- A **Rescore** reads only what a **Trial**'s **Cleanup** left; an **Evaluator** that needs more can only score **Trials** that are run again
- Each **Trial** that got as far as rendering has exactly one **Trial dir**; a **Trial** whose configs failed to render has none
- A **Backend** has exactly one **Evaluator** at a time; changing it gives a new **Evaluator id**
- A complete **Trial** has at most one score per **Evaluator id**; a **Rescore** adds one, never replaces one
- A score is kept under the **Evaluator id** of the **Evaluator** that actually ran at its evaluate step, not the one the fit or **Rescore** started with
- A fit or **Rescore** stops when its **Evaluator** changes under it; its running **Trials** are still collected
- A **Retry** of the first **Trial** counts as the first **Trial** when deciding whether the setup is broken
- A failed **Cleanup** of a **Study**'s first **Trial** means the setup is broken and stops the fit; the **Trial** itself stays complete. A later failed **Cleanup** is only warned about and counted

## Flagged ambiguities

- "Target" meant only a daily series — resolved: a **Target** can also be a set of dated events, a windowed count or a rate, so the plague **Project**'s data fit without binning.
- "Timeout failure" covered only the time limit; an out-of-memory kill has the same either-cause character — resolved: widened to **Resource-limit failure**.
- "failure streak" could mean consecutive failed **Trials** or consecutive failed sacct/squeue calls — resolved: the former keeps the name, the latter is a **Command outage**.
- "second study" for a different fitting problem (other **Fit parameters**, other fixed inputs) clashed with the minimiser's **Study** — resolved: that is a separate **Fit** with its own **Trial database**, even when an earlier **Fit** is a special case of it and supplies its **Seeded Trials**; a **Study** only differs from the previous one in bounds or not at all.
- "study" for one application of the fitter clashed with the minimiser's **Study** — resolved: **Project**.
