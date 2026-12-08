# Record the Evaluator that ran; don't pin it or guess it

A job reads its evaluator script at its evaluate step, possibly hours after the fit computed its Evaluator id, so an edit made during a fit (or across a resume) would put new-script scores under the old id. So each job records what actually ran: prepare writes the id-form command to `evaluator_command` in its Trial (or rescore) dir, and `job.sh` copies the script's bytes to `evaluator_script` just before evaluating. Collect computes the id from those two files with the one recipe in `evaluator.py`, and keys the score by it. If that id differs from the fit's, the fit stops submitting, drains and raises; a rescore discards that result, drains and asks to be rerun.

## Considered Options

- **Check the id only before preparing each Trial.** Cheap, but Trials already in flight evaluate with the new script and are scored under the old id. Kept only as an early stop, beside the recorded check.
- **Recompute the id when collecting.** It cannot tell whether a Trial evaluated before or after the edit, so it guesses, and a Trial evaluated before the edit but polled after it is a false positive.
- **Pin the script by running a copy of it from the Trial dir.** Changes behaviour (relative imports, `__file__`) and the command itself. Rejected.
- **Hash in bash with `sha256sum` inside `job.sh`.** One file, but a second implementation of the id recipe, out of reach of the golden tests. Rejected.

## Consequences

- `job.sh` copies a file it does not run; if the copy fails, the evaluate step fails (a Model failure, as with a missing script).
- A Trial dir without `evaluator_command` came from an older june-fit and is scored under the fit's id, unchecked.
- An edit made between the copy and the interpreter reading the script is still missed; that window is accepted.
