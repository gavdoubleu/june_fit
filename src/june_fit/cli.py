"""june-fit command-line interface."""

from __future__ import annotations

import argparse
import json
import shlex
import shutil
import sys
import tempfile
from pathlib import Path

from june_fit import fit_loop, fit_spec, fit_status, landscape, minimiser, renderer, rescore, trial_frame, trial_store
from june_fit.backends import SlurmUnreachable, sbatch_flags
from june_fit.evaluator import Evaluator


def validate(arguments: argparse.Namespace) -> int:
    spec = fit_spec.load(arguments.fit_path)
    if not spec.paths.workdir.is_dir():
        raise fit_spec.FitSpecError([f"workdir does not exist: {spec.paths.workdir}"])
    spec.paths.trial_root.mkdir(parents=True, exist_ok=True)
    scratch = Path(tempfile.mkdtemp(prefix=".validate-", dir=spec.paths.trial_root))
    try:
        renderer.render(spec, spec.initial_values(), renderer.RenderTarget.validate(spec, scratch))
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    for warning in spec.warnings():
        print(f"warning: {warning}", file=sys.stderr)
    if spec.execution.slurm is not None:
        print(f"sbatch flags: {shlex.join(sbatch_flags(spec.execution.slurm))}")
    if spec.rescore_execution is not None and spec.rescore_execution.slurm is not None:
        print(f"rescore sbatch flags: {shlex.join(sbatch_flags(spec.rescore_execution.slurm))}")
    print(f"{spec.path}: ok")
    return 0


def find_trial(view: fit_status.FitView, trial_number: int) -> trial_store.TrialRecord:
    for trial in view.trials:
        if trial.trial_number == trial_number:
            return trial
    raise fit_status.FitStatusError(f"no Trial {trial_number} in {view.source}")


def report_render(report: renderer.RenderReport) -> None:
    print(
        f"rendered {len(report.rendered_files)} and copied {len(report.copied_files)} file(s) into {report.config_dir}"
    )
    print(f"config hash {report.config_hash}")


def render(arguments: argparse.Namespace) -> int:
    spec = fit_spec.load(arguments.fit_path)
    out_dir = arguments.out.resolve()
    if arguments.trial is None:
        report = renderer.render(spec, spec.initial_values(), renderer.RenderTarget.by_hand(spec, out_dir))
    else:
        trial = find_trial(fit_status.load_view(spec), arguments.trial)
        report = renderer.render(spec, trial.params, renderer.RenderTarget.replay(spec, trial, out_dir))
        print(f"trial {trial.trial_number} ({trial.state})")
    report_render(report)
    return 0


def fit(arguments: argparse.Namespace) -> int:
    spec = fit_spec.load(arguments.fit_path)
    if arguments.seed_from is not None and not arguments.new_study:
        build_parser().error("--seed-from needs --new-study")
    if arguments.seed_at and arguments.seed_from is None:
        build_parser().error("--seed-at needs --seed-from")
    seed_at = dict(arguments.seed_at)
    if len(seed_at) < len(arguments.seed_at):
        build_parser().error("--seed-at names a Fit parameter twice")
    seed_from = None if arguments.seed_from is None else fit_spec.load(arguments.seed_from)
    try:
        summary = fit_loop.run_fit(spec, new_study=arguments.new_study, seed_from=seed_from, seed_at=seed_at)
    except fit_loop.Detached as detached:
        print(f"june-fit fit: {detached}", file=sys.stderr)
        return 130
    print(f"fit '{spec.name}' done: {summary.complete} complete, {summary.failed} failed")
    return 0


def parameter_value(text: str) -> tuple[str, float]:
    """A --seed-at argument, NAME=VALUE, with a whole number kept as an int."""
    name, separator, value = text.partition("=")
    for number in (int, float):
        try:
            if separator and name:
                return name.strip(), number(value)
        except ValueError:
            continue
    raise argparse.ArgumentTypeError(f"must be NAME=NUMBER, got {text!r}")


def chosen_evaluator(spec: fit_spec.FitSpec, arguments: argparse.Namespace) -> tuple[str, bool]:
    """The evaluator_id to rank by, and whether it is the current evaluate command's."""
    current = Evaluator.of(spec).id
    chosen = arguments.evaluator_id or current
    return chosen, chosen == current


def status(arguments: argparse.Namespace) -> int:
    spec = fit_spec.load(arguments.fit_path)
    view = fit_status.load_view(spec)
    evaluator, is_current = chosen_evaluator(spec, arguments)
    summary = fit_status.summarise(spec, view, evaluator, arguments.top)
    if arguments.json:
        print(json.dumps(summary, indent=2))
    else:
        print(fit_status.format_status(summary, view.fitter, is_current))
    return 0


def no_best_message(command: str, summary: dict) -> str:
    message = f"june-fit {command}: no complete Trial scored by evaluator {summary['evaluator_id']}"
    if summary["unscored"]:
        message += f"; unscored by it: {fit_status.format_numbers(summary['unscored'])}"
    for other_id, count in summary["other_evaluators"].items():
        message += f"\n  other evaluator {other_id}: {count} score(s) (select with --evaluator-id)"
    return message


def best(arguments: argparse.Namespace) -> int:
    spec = fit_spec.load(arguments.fit_path)
    view = fit_status.load_view(spec)
    evaluator, _ = chosen_evaluator(spec, arguments)
    summary = fit_status.best_summary(view, evaluator)
    if arguments.json:
        print(json.dumps(summary, indent=2))
    if summary["best"] is None:
        print(no_best_message("best", summary), file=sys.stderr)
        return 1
    if not arguments.json:
        entry = summary["best"]
        print(f"trial {entry['trial_number']}  loss {entry['loss']:.6g}")
        for name, value in entry["params"].items():
            print(f"  {name} = {value}")
    return 0


def apply_best(arguments: argparse.Namespace) -> int:
    spec = fit_spec.load(arguments.fit_path)
    out_dir = arguments.out.resolve()
    view = fit_status.load_view(spec)
    evaluator, _ = chosen_evaluator(spec, arguments)
    summary = fit_status.best_summary(view, evaluator)
    if summary["best"] is None:
        print(no_best_message("apply-best", summary), file=sys.stderr)
        return 1
    trial = find_trial(view, summary["best"]["trial_number"])
    report = renderer.render(spec, trial.params, renderer.RenderTarget.replay(spec, trial, out_dir))
    print(f"trial {trial.trial_number}  loss {summary['best']['loss']:.6g}")
    report_render(report)
    return 0


def plot_landscape(arguments: argparse.Namespace) -> int:
    spec = fit_spec.load(arguments.fit_path)
    view = fit_status.load_view(spec)
    evaluator, _ = chosen_evaluator(spec, arguments)
    plots = landscape.build(spec, view, evaluator, log_loss=arguments.log_loss)
    if plots.plotted == 0:
        print(no_best_message("landscape", fit_status.best_summary(view, evaluator)), file=sys.stderr)
        return 1
    out = arguments.out.resolve()
    landscape.write_html(spec, plots, evaluator, out)
    print(f"plotted {plots.plotted} Trial(s) into {out}")
    if plots.out_of_bounds:
        print(f"left out {len(plots.out_of_bounds)} Trial(s) outside the current bounds or Fit parameters")
    return 0


def rescore_trials(arguments: argparse.Namespace) -> int:
    spec = fit_spec.load(arguments.fit_path)
    try:
        summary = rescore.run_rescore(spec)
    except KeyboardInterrupt:
        print("june-fit rescore: interrupted; run rescore again to finish", file=sys.stderr)
        return 130
    except SlurmUnreachable as error:
        print(f"june-fit rescore: {error}. Stopped; run rescore again to score the rest", file=sys.stderr)
        return 1
    print(f"rescored {summary.scored} Trial(s) with evaluator {summary.evaluator_id}")
    if summary.failures:
        print(f"june-fit rescore: {len(summary.failures)} Trial(s) not scored:", file=sys.stderr)
        for failure in summary.failures:
            print(f"  {failure}", file=sys.stderr)
    if summary.submit_error is not None:
        print(
            f"june-fit rescore: {summary.submit_error}. Stopped submitting; run rescore again to score the rest",
            file=sys.stderr,
        )
    if summary.evaluator_change is not None:
        old_id, new_id = summary.evaluator_change
        print(
            f"june-fit rescore: evaluator changed during the rescore ({old_id} → {new_id}); run rescore again",
            file=sys.stderr,
        )
    if summary.failures or summary.evaluator_change is not None or summary.submit_error is not None:
        return 1
    return 0


def add_evaluator_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--evaluator-id", help="rank by scores from this evaluator_id instead of the current evaluate command's"
    )


def add_ranking_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("fit_path", type=Path)
    add_evaluator_option(parser)
    parser.add_argument("--json", action="store_true", help="print JSON instead of a table")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="june-fit")
    subcommands = parser.add_subparsers(dest="command", required=True)
    validate_parser = subcommands.add_parser("validate", help="check fit.yaml and render the initial values")
    validate_parser.add_argument("fit_path", type=Path)
    validate_parser.set_defaults(handler=validate)
    render_parser = subcommands.add_parser("render", help="render the templates with the initial values or a Trial's")
    render_parser.add_argument("fit_path", type=Path)
    render_parser.add_argument("--out", type=Path, required=True, help="empty or absent dir to write configs into")
    render_parser.add_argument("--trial", type=int, help="render this Trial's values and seed instead of the initial values")
    render_parser.set_defaults(handler=render)
    fit_parser = subcommands.add_parser("fit", help="run Trials, up to max_concurrent at once, until n_trials complete or max_hours pass")
    fit_parser.add_argument("fit_path", type=Path)
    fit_parser.add_argument(
        "--new-study",
        action="store_true",
        help="start a new Study, seeded with this spec's complete Trials scored by the current evaluator",
    )
    fit_parser.add_argument(
        "--seed-from",
        type=Path,
        metavar="EARLIER_FIT_YAML",
        help="with --new-study: also seed the Trials of this earlier spec, read from its own trial_root. It may differ "
        "only in parameter bounds and, with --seed-at, in lacking Fit parameters; Trials outside the current "
        "bounds are not seeded",
    )
    fit_parser.add_argument(
        "--seed-at",
        type=parameter_value,
        action="append",
        default=[],
        metavar="NAME=VALUE",
        help="with --seed-from: the value a Fit parameter the earlier spec lacks had in its Trials; repeat for each. "
        "Refused unless the current templates, at that value, render the configs those Trials ran",
    )
    fit_parser.set_defaults(handler=fit)
    status_parser = subcommands.add_parser(
        "status", help="show counts by state, running Trials, the top Trials by loss, failure streak and budget"
    )
    add_ranking_options(status_parser)
    status_parser.add_argument("--top", type=int, default=fit_status.DEFAULT_TOP, help="how many Trials to rank")
    status_parser.set_defaults(handler=status)
    best_parser = subcommands.add_parser("best", help="print the best Trial's number, loss and params")
    add_ranking_options(best_parser)
    best_parser.set_defaults(handler=best)
    apply_best_parser = subcommands.add_parser("apply-best", help="render the templates with the best Trial's values")
    apply_best_parser.add_argument("fit_path", type=Path)
    apply_best_parser.add_argument("--out", type=Path, required=True, help="empty or absent dir to write configs into, as config_dir")
    add_evaluator_option(apply_best_parser)
    apply_best_parser.set_defaults(handler=apply_best)
    landscape_parser = subcommands.add_parser(
        "landscape", help="write an HTML page of Optuna's plots of loss against the Fit parameters"
    )
    landscape_parser.add_argument("fit_path", type=Path)
    landscape_parser.add_argument("--out", type=Path, default=Path("landscape.html"), help="HTML file to write")
    landscape_parser.add_argument("--log-loss", action="store_true", help="plot log10 of the loss")
    add_evaluator_option(landscape_parser)
    landscape_parser.set_defaults(handler=plot_landscape)
    rescore_parser = subcommands.add_parser(
        "rescore", help="score complete Trials with the current evaluate command, without rerunning the model"
    )
    rescore_parser.add_argument("fit_path", type=Path)
    rescore_parser.set_defaults(handler=rescore_trials)
    return parser


def main(argv: list[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        return arguments.handler(arguments)
    except (
        fit_spec.FitSpecError,
        renderer.RenderError,
        fit_loop.FitLoopError,
        minimiser.MinimiserError,
        trial_store.TrialStoreError,
        fit_status.FitStatusError,
        trial_frame.TrialDirExists,
    ) as error:
        print(f"june-fit {arguments.command}: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
