# Cleanup is a core job step, after evaluate, outside the spec hash

A plague Trial's events file is about 1.2 GB, and a fit needs hundreds of Trials, so the model output has to shrink once a Trial is scored. Rescore still has to read whatever is left. So a Backend may name an optional `cleanup` command. `job.sh` runs it only after run and evaluate have both exited 0, and rescore jobs never run it. A failed cleanup leaves the output in place and is warned about; it never fails the Trial, as its score is already valid. What the cleanup does to the model output is entirely the Project's choice: summarise, compress or delete. It never touches the core's own files in the Trial dir, because the core reads them after the job ends: collect reads the result and exit codes, and resume reads the manifest. The core only runs the command and records it, filled, in the Trial dir as `cleanup_command`. That record is never hashed.

## Considered Options

- **Chain cleanup onto the evaluate command** (`evaluate.py … && cleanup.py …`). No core change, but every Rescore would run it again, and a cleanup failure would make the evaluate step fail, turning a Trial with a valid score into a Model failure. The Evaluator id would also hash the cleanup's text but not its script.
- **Let the evaluate script delete its own input.** No core change, but scoring and storage get mixed, and any change to what is kept would change the Evaluator id even when scoring is the same.
- **Put the cleanup command in the spec hash.** The spec hash identifies the fitting problem, and cleanup changes no loss. Hashing it would refuse a resume after a mid-fit change to what is kept. Instead, the Project's kept output describes its own format, and its Evaluator refuses a format it can't read.

## Consequences

- A Trial whose cleanup failed still has its full output. Nothing deletes that output automatically. The cleanup's exit code is recorded with run and evaluate, collect warns, and `status` counts these Trials.
- A failed cleanup of a Study's first Trial stops the fit as a broken setup, because a systematic cleanup bug would otherwise fill the disk without anyone noticing. Later failures are only counted; there is no cleanup-failure streak.
- Trials of one fit may keep different things. Only the Project can tell them apart, from the format each one records.
- Whatever the Project keeps, its Evaluator must read it as stored; the core has no unpack step before a Rescore. Compressing the core's own files is left as a possible later core feature.
- Cleanup never runs for a failed Trial, so failed Trials keep their full model output as evidence. Deleting it is a manual job, or a later core feature.
