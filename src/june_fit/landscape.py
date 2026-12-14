"""`june-fit landscape`: Optuna's plots of loss against Fit parameters, in one HTML page.

The plots are drawn from the Trial database, not the Study: every Study's complete Trials, ranked
by one evaluator_id, go into a throwaway in-memory Optuna study. Trials outside the current bounds
or with other Fit parameters (from an earlier spec) are left out, since Optuna cannot place them on the current axes.
"""

from __future__ import annotations

import html
import math
import warnings
from dataclasses import dataclass
from pathlib import Path

import optuna
import optuna.visualization as vis
from optuna.exceptions import ExperimentalWarning

from june_fit import fit_status
from june_fit.fit_spec import FitSpec
from june_fit.minimiser import distributions


@dataclass(frozen=True)
class Landscape:
    study: optuna.Study
    plotted: int
    out_of_bounds: list[int]
    log_loss: bool


def build(spec: FitSpec, view: fit_status.FitView, evaluator_id: str, log_loss: bool = False) -> Landscape:
    """An in-memory Study of the complete Trials scored by evaluator_id that lie within the bounds."""
    space = distributions(spec)
    plotted, out_of_bounds = [], []
    for entry in fit_status.ranked(view, evaluator_id):
        params = entry["params"]
        if not spec.contains(params):
            out_of_bounds.append(entry["trial_number"])
            continue
        loss = math.log10(entry["loss"]) if log_loss else entry["loss"]
        plotted.append(
            optuna.trial.create_trial(
                params=params,
                distributions=space,
                value=loss,
                user_attrs={"trial_number": entry["trial_number"], "loss": entry["loss"]},
            )
        )
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    study = optuna.create_study(study_name=spec.name, direction="minimize")
    study.add_trials(plotted)
    return Landscape(study, len(plotted), sorted(out_of_bounds), log_loss)


def figures(landscape: Landscape) -> list[tuple[str, object]]:
    """(heading, plotly Figure) for each plot; importances only with two or more parameters."""
    study = landscape.study
    target_name = "log10(loss)" if landscape.log_loss else "loss"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", ExperimentalWarning)
        plots = [
            ("Loss against each parameter", vis.plot_slice(study, target_name=target_name)),
            ("Trials for each pair of parameters, coloured by loss rank", vis.plot_rank(study, target_name=target_name)),
            ("Interpolated loss for each pair of parameters", vis.plot_contour(study, target_name=target_name)),
            ("Parameter values of each Trial", vis.plot_parallel_coordinate(study, target_name=target_name)),
        ]
        if len(study.trials[0].params) >= 2:
            plots.append(("Parameter importances (PED-ANOVA)", vis.plot_param_importances(study, target_name=target_name)))
    return plots


def write_html(spec: FitSpec, landscape: Landscape, evaluator_id: str, out: Path) -> None:
    """One self-contained page: plotly.js inlined once, so it opens offline."""
    best = landscape.study.best_trial
    best_params = ", ".join(f"{name}={value:.6g}" for name, value in best.params.items())
    notes = [
        f"{landscape.plotted} complete Trial(s) scored by evaluator {evaluator_id}.",
        f"Best: Trial {best.user_attrs['trial_number']}, loss {best.user_attrs['loss']:.6g} ({best_params}).",
    ]
    if landscape.out_of_bounds:
        notes.append(f"Left out, outside the current bounds or Fit parameters: Trials {fit_status.format_numbers(landscape.out_of_bounds)}.")
    notes.append(
        "The contour plot interpolates between Trials: where they are sparse its valleys may not be real. "
        "The slice and rank plots show only Trials that ran."
    )
    sections = []
    for index, (heading, figure) in enumerate(figures(landscape)):
        plot = figure.to_html(full_html=False, include_plotlyjs=index == 0)
        sections.append(f"<h2>{html.escape(heading)}</h2>\n{plot}")
    title = html.escape(f"Landscape: {spec.name}")
    page = (
        f"<!DOCTYPE html>\n<html><head><meta charset='utf-8'><title>{title}</title></head>\n"
        f"<body style='font-family: sans-serif'>\n<h1>{title}</h1>\n"
        + "".join(f"<p>{html.escape(note)}</p>\n" for note in notes)
        + "\n".join(sections)
        + "\n</body></html>\n"
    )
    out.write_text(page)
