"""june-fit command-line interface."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

from june_fit import fit_loop, fit_spec, fit_status, minimiser, renderer, trial_frame, trial_store


def validate(arguments: argparse.Namespace) -> int:
    spec = fit_spec.load(arguments.fit_path)
    if not spec.workdir.is_dir():
        raise fit_spec.FitSpecError([f"workdir does not exist: {spec.workdir}"])
    spec.trial_root.mkdir(parents=True, exist_ok=True)
    scratch = Path(tempfile.mkdtemp(prefix=".validate-", dir=spec.trial_root))
    try:
        builtins = {
            "trial_dir": str(scratch),
            "config_dir": str(scratch / "config"),
            "seed": spec.seed,
            "trial_id": "validate",
        }
        renderer.render(spec, spec.initial_values(), builtins, scratch / "config")
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    print(f"{spec.path}: ok")
    return 0


def hand_builtins(out_dir: Path, seed: int, trial_id: str) -> dict:
    """Built-ins for a render by hand: DIR stands in for config_dir and trial_dir, so a hand run writes beside its configs."""
    return {"trial_dir": str(out_dir), "config_dir": str(out_dir), "seed": seed, "trial_id": trial_id}


def render_trial(
    spec: fit_spec.FitSpec, trial: trial_store.TrialRecord, out_dir: Path, replace: bool = False
) -> renderer.RenderReport:
    """Render a Trial's values and seed, with its trial_id, into out_dir; the spec must be the one the Trial ran with."""
    if trial.spec_hash is not None and trial.spec_hash != spec.spec_hash():
        raise renderer.RenderError(
            f"Trial {trial.trial_number} ran with spec hash {trial.spec_hash}, but {spec.path} now hashes to "
            f"{spec.spec_hash()}: Fit parameters, templates, render_glob, run command, run_vars or seed changed, "
            "so the output would not be the config the Trial ran"
        )
    trial_id = trial_frame.trial_dir_for(spec, trial.trial_number).name
    return renderer.render(spec, trial.params, hand_builtins(out_dir, trial.seed, trial_id), out_dir, replace)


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
        report = renderer.render(spec, spec.initial_values(), hand_builtins(out_dir, spec.seed, "render"), out_dir)
    else:
        trial = find_trial(fit_status.load_view(spec), arguments.trial)
        report = render_trial(spec, trial, out_dir)
        print(f"trial {trial.trial_number} ({trial.state})")
    report_render(report)
    return 0


def fit(arguments: argparse.Namespace) -> int:
    spec = fit_spec.load(arguments.fit_path)
    try:
        summary = fit_loop.run_fit(spec)
    except fit_loop.Detached as detached:
        print(f"june-fit fit: {detached}", file=sys.stderr)
        return 130
    print(f"fit '{spec.name}' done: {summary.complete} complete, {summary.failed} failed")
    return 0


def chosen_evaluator(spec: fit_spec.FitSpec, arguments: argparse.Namespace) -> tuple[str, bool]:
    """The evaluator_id to rank by, and whether it is the current evaluate command's."""
    current = trial_frame.evaluator_id(spec)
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
    if renderer.is_non_empty_dir(out_dir) and not arguments.force:
        raise renderer.RenderError(f"output dir is not empty: {out_dir}; use --force to replace it")
    view = fit_status.load_view(spec)
    evaluator, _ = chosen_evaluator(spec, arguments)
    summary = fit_status.best_summary(view, evaluator)
    if summary["best"] is None:
        print(no_best_message("apply-best", summary), file=sys.stderr)
        return 1
    trial = find_trial(view, summary["best"]["trial_number"])
    report = render_trial(spec, trial, out_dir, replace=arguments.force)
    print(f"trial {trial.trial_number}  loss {summary['best']['loss']:.6g}")
    report_render(report)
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
    apply_best_parser.add_argument("--out", type=Path, required=True, help="dir to write configs into, as config_dir")
    apply_best_parser.add_argument("--force", action="store_true", help="replace a non-empty --out dir")
    add_evaluator_option(apply_best_parser)
    apply_best_parser.set_defaults(handler=apply_best)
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
    ) as error:
        print(f"june-fit {arguments.command}: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
