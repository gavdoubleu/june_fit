"""`june-fit landscape`: plots of loss against Fit parameters, in one self-contained HTML page.

The plots are drawn from the Trial database, not the Study: every Study's complete Trials scored by
one evaluator_id. Trials outside the current bounds or with other Fit parameters (from an earlier
spec) are left out, since they cannot be placed on the current axes.

Each plot is followed by a collapsible explanation. Plots: loss against each parameter, a corner of
pair plots coloured by loss rank, a corner of interpolated loss contours, parallel coordinates,
PED-ANOVA importances (Optuna's), and a PCA plane of the parameters with each component's equation.
"""

from __future__ import annotations

import html
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import optuna
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from scipy.interpolate import griddata

from june_fit import fit_status
from june_fit.fit_spec import FitSpec

# Light-surface palette (sequential blue ramp of the reference data-viz palette).
SURFACE = "#ffffff"
TEXT = "#191919"
TEXT_SECONDARY = "#555555"
GRID = "#e3e3e3"
AXIS_LINE = "#8c8c8c"
POINT = "#1b64be"  # 5.9:1 against the surface
BEST = "#f47230"  # always drawn with a dark outline, so it holds contrast on any fill
# Low loss dark. The lightest step still clears 2:1 against the surface, so no Trial disappears.
RANK_SCALE = [[0.0, "#0e3d7e"], [0.25, "#1757ac"], [0.5, "#2370cd"], [0.75, "#519ced"], [1.0, "#84b9f3"]]
# Filled contours: low loss dark, high loss pale; Trials are drawn over it in dark ink.
CONTOUR_SCALE = [
    [0.0, "#0e3d7e"],
    [0.2, "#1757ac"],
    [0.4, "#2370cd"],
    [0.6, "#519ced"],
    [0.8, "#9dc8f7"],
    [1.0, "#e6f1fd"],
]
FONT = dict(family="system-ui, -apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif", size=15, color=TEXT)
TICK_FONT = dict(size=13, color=TEXT_SECONDARY)
GRID_POINTS = 60
PLOTLY_CONFIG = {"displaylogo": False, "responsive": True}


@dataclass(frozen=True)
class Landscape:
    names: list[str]
    log_scale: list[bool]
    bounds: list[tuple[float, float]]
    values: np.ndarray  # (Trials, parameters), as fitted
    losses: np.ndarray
    trial_numbers: list[int]
    out_of_bounds: list[int]
    log_loss: bool

    @property
    def plotted(self) -> int:
        return len(self.losses)

    @property
    def best(self) -> int:
        return int(np.argmin(self.losses))

    def coords(self) -> np.ndarray:
        """Values on each parameter's own scale: log10 for log-scale parameters."""
        return np.column_stack(
            [np.log10(self.values[:, k]) if log else self.values[:, k] for k, log in enumerate(self.log_scale)]
        )

    def coord_bounds(self) -> list[tuple[float, float]]:
        return [(math.log10(lo), math.log10(hi)) if log else (lo, hi) for (lo, hi), log in zip(self.bounds, self.log_scale)]

    def contour_values(self) -> tuple[np.ndarray, str]:
        """log10 loss when every loss is positive, so a few large losses do not swamp the colours."""
        if np.all(self.losses > 0):
            return np.log10(self.losses), "log₁₀ loss"
        return self.losses, "loss"

    def rank_fraction(self) -> np.ndarray:
        """0 for the best Trial, 1 for the worst."""
        order = np.argsort(np.argsort(self.losses, kind="stable"), kind="stable")
        return order / max(self.plotted - 1, 1)

    def hover(self) -> list[str]:
        return [
            f"Trial {number}<br>loss {loss:.6g}<br>"
            + "<br>".join(f"{name} = {value:.4g}" for name, value in zip(self.names, row))
            for number, loss, row in zip(self.trial_numbers, self.losses, self.values)
        ]


def build(spec: FitSpec, view: fit_status.FitView, evaluator_id: str, log_loss: bool = False) -> Landscape:
    """The complete Trials scored by evaluator_id that lie within the current bounds."""
    names = list(spec.parameters)
    rows, losses, numbers, out_of_bounds = [], [], [], []
    for entry in fit_status.ranked(view, evaluator_id):
        if not spec.contains(entry["params"]):
            out_of_bounds.append(entry["trial_number"])
            continue
        rows.append([float(entry["params"][name]) for name in names])
        losses.append(float(entry["loss"]))
        numbers.append(entry["trial_number"])
    loss_array = np.array(losses)
    if log_loss and np.any(loss_array <= 0):
        raise fit_status.FitStatusError("--log-loss needs every loss to be positive")
    return Landscape(
        names=names,
        log_scale=[spec.parameters[name].scale == "log" for name in names],
        bounds=[(spec.parameters[name].lower, spec.parameters[name].upper) for name in names],
        values=np.array(rows).reshape(len(rows), len(names)),
        losses=loss_array,
        trial_numbers=numbers,
        out_of_bounds=sorted(out_of_bounds),
        log_loss=log_loss,
    )


# --- figure helpers -------------------------------------------------------------------------------


def wrap(name: str) -> str:
    """Break a long snake_case name over two lines at the underscore nearest its middle."""
    if len(name) <= 16 or "_" not in name:
        return name
    cuts = [i for i, char in enumerate(name) if char == "_"]
    cut = min(cuts, key=lambda i: abs(i - len(name) / 2))
    return f"{name[:cut]}<br>{name[cut + 1:]}"


def base_layout(figure: go.Figure, height: int, **margin: int) -> None:
    figure.update_layout(
        height=height,
        font=FONT,
        paper_bgcolor=SURFACE,
        plot_bgcolor=SURFACE,
        margin=dict(l=margin.get("l", 110), r=margin.get("r", 40), t=margin.get("t", 60), b=margin.get("b", 90)),
        hoverlabel=dict(font=dict(size=14), bgcolor=SURFACE, bordercolor=AXIS_LINE),
        legend=dict(orientation="h", x=0, xanchor="left", y=1.02, yanchor="bottom", font=dict(size=14)),
    )


def style_axis(axis: dict, log: bool, coord_range: tuple[float, float] | None = None) -> dict:
    axis.update(
        showline=True,
        linecolor=AXIS_LINE,
        mirror=False,
        gridcolor=GRID,
        zeroline=False,
        ticks="outside",
        tickcolor=AXIS_LINE,
        tickfont=TICK_FONT,
        title_font=dict(size=15, color=TEXT),
        title_standoff=10,
    )
    if log:
        axis.update(type="log", dtick=1, exponentformat="power", showexponent="all")
    else:
        axis.update(nticks=6)
    if coord_range is not None:
        lo, hi = coord_range
        pad = 0.03 * (hi - lo)
        axis.update(range=[lo - pad, hi + pad])  # log axes take their range in log10 units, as coords are
    return axis


def best_marker(x, y, show_legend: bool, name: str, size: int = 18) -> go.Scatter:
    return go.Scatter(
        x=[x],
        y=[y],
        mode="markers",
        name=name,
        legendgroup="best",
        showlegend=show_legend,
        marker=dict(symbol="star", size=size, color=BEST, line=dict(color=TEXT, width=1.5)),
        hoverinfo="skip",
    )


def raw(coord: np.ndarray, log: bool) -> np.ndarray:
    return np.power(10.0, coord) if log else coord


def rank_colorbar(landscape: Landscape) -> dict:
    quantiles = [0.0, 0.25, 0.5, 0.75, 1.0]
    losses = np.quantile(landscape.losses, quantiles)
    labels = [f"{loss:.3g}" for loss in losses]
    labels[0] += " (best)"
    labels[-1] += " (worst)"
    return dict(
        title=dict(text="loss<br>(by rank)", font=dict(size=14)),
        tickvals=quantiles,
        ticktext=labels,
        tickfont=TICK_FONT,
        len=0.8,
        thickness=16,
    )


def interpolate(xs: np.ndarray, ys: np.ndarray, zs: np.ndarray, x_range, y_range) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Linear interpolation on a grid over the given ranges, scaled to a unit square; NaN outside the Trials' hull."""
    gx = np.linspace(*x_range, GRID_POINTS)
    gy = np.linspace(*y_range, GRID_POINTS)
    x_span = (x_range[1] - x_range[0]) or 1.0
    y_span = (y_range[1] - y_range[0]) or 1.0
    points = np.column_stack([(xs - x_range[0]) / x_span, (ys - y_range[0]) / y_span])
    mesh_x, mesh_y = np.meshgrid((gx - x_range[0]) / x_span, (gy - y_range[0]) / y_span)
    try:
        grid = griddata(points, zs, (mesh_x, mesh_y), method="linear")
    except Exception:  # too few or collinear Trials: no surface to draw
        grid = np.full(mesh_x.shape, np.nan)
    return gx, gy, grid


# --- the plots -------------------------------------------------------------------------------------


def slice_figure(landscape: Landscape) -> go.Figure:
    n = len(landscape.names)
    cols = 2 if n > 1 else 1
    rows = math.ceil(n / cols)
    figure = make_subplots(
        rows=rows, cols=cols, horizontal_spacing=0.1, vertical_spacing=min(0.35 / max(rows - 1, 1), 0.18)
    )
    bounds = landscape.coord_bounds()
    hover = landscape.hover()
    best = landscape.best
    y_title = "loss (log axis)" if landscape.log_loss else "loss"
    for k, name in enumerate(landscape.names):
        row, col = k // cols + 1, k % cols + 1
        log = landscape.log_scale[k]
        first = k == 0
        figure.add_trace(
            go.Scatter(
                x=landscape.values[:, k],
                y=landscape.losses,
                mode="markers",
                name="Trial",
                legendgroup="trial",
                showlegend=first,
                marker=dict(size=8, color=POINT, opacity=0.8, line=dict(color=SURFACE, width=1)),
                text=hover,
                hovertemplate="%{text}<extra></extra>",
            ),
            row=row,
            col=col,
        )
        figure.add_trace(
            best_marker(
                landscape.values[best, k],
                landscape.losses[best],
                first,
                f"best (Trial {landscape.trial_numbers[best]})",
                size=14,
            ),
            row=row,
            col=col,
        )
        style_axis(figure.layout[axis_name("x", k)], log, bounds[k]).update(title_text=name)
        y_axis = style_axis(figure.layout[axis_name("y", k)], False)
        y_axis.update(title_text=y_title if col == 1 else None)
        if landscape.log_loss:
            y_axis.update(type="log", dtick=None, exponentformat="power")
    base_layout(figure, height=380 * rows + 120, t=70)
    return figure


def axis_name(letter: str, index: int) -> str:
    return f"{letter}axis" if index == 0 else f"{letter}axis{index + 1}"


def corner_figure(landscape: Landscape, contour: bool) -> go.Figure:
    """Lower triangle: x = parameter c, y = parameter r + 1, for c <= r."""
    n = len(landscape.names)
    m = n - 1
    specs = [[{} if c <= r else None for c in range(m)] for r in range(m)]
    figure = make_subplots(rows=m, cols=m, specs=specs, horizontal_spacing=0.035, vertical_spacing=0.035)
    coords = landscape.coords()
    bounds = landscape.coord_bounds()
    hover = landscape.hover()
    best = landscape.best
    z_values, z_label = landscape.contour_values()
    rank = landscape.rank_fraction()
    axis_index = 0
    for r in range(m):
        for c in range(r + 1):
            xi, yi = c, r + 1
            x_log, y_log = landscape.log_scale[xi], landscape.log_scale[yi]
            first = axis_index == 0
            if contour:
                gx, gy, grid = interpolate(coords[:, xi], coords[:, yi], z_values, bounds[xi], bounds[yi])
                figure.add_trace(
                    go.Contour(
                        x=raw(gx, x_log),
                        y=raw(gy, y_log),
                        z=grid,
                        coloraxis="coloraxis",
                        contours=dict(coloring="fill", showlines=True),
                        line=dict(width=0.6, color="rgba(255,255,255,0.55)"),
                        ncontours=16,
                        connectgaps=False,
                        hovertemplate=f"{landscape.names[xi]} = %{{x:.4g}}<br>{landscape.names[yi]} = %{{y:.4g}}"
                        f"<br>{z_label} ≈ %{{z:.3f}}<extra>interpolated</extra>",
                    ),
                    row=r + 1,
                    col=c + 1,
                )
                marker = dict(size=4, color=TEXT, opacity=0.55)
                order = np.arange(landscape.plotted)
            else:
                order = np.argsort(-rank)  # worst first, so the best Trials are drawn on top
                marker = dict(
                    size=7, color=rank[order], coloraxis="coloraxis", opacity=0.9, line=dict(color=SURFACE, width=0.75)
                )
            figure.add_trace(
                go.Scatter(
                    x=landscape.values[order, xi],
                    y=landscape.values[order, yi],
                    mode="markers",
                    name="Trial",
                    showlegend=False,
                    marker=marker,
                    text=[hover[i] for i in order],
                    hovertemplate="%{text}<extra></extra>",
                ),
                row=r + 1,
                col=c + 1,
            )
            figure.add_trace(
                best_marker(
                    landscape.values[best, xi],
                    landscape.values[best, yi],
                    first,
                    f"best (Trial {landscape.trial_numbers[best]})",
                ),
                row=r + 1,
                col=c + 1,
            )
            x_axis = style_axis(figure.layout[axis_name("x", axis_index)], x_log, bounds[xi])
            y_axis = style_axis(figure.layout[axis_name("y", axis_index)], y_log, bounds[yi])
            x_axis.update(title_text=wrap(landscape.names[xi]) if r == m - 1 else None, showticklabels=r == m - 1)
            y_axis.update(title_text=wrap(landscape.names[yi]) if c == 0 else None, showticklabels=c == 0)
            axis_index += 1
    if contour:
        figure.update_layout(
            coloraxis=dict(
                colorscale=CONTOUR_SCALE,
                colorbar=dict(title=dict(text=z_label, font=dict(size=14)), tickfont=TICK_FONT, len=0.8, thickness=16),
            )
        )
    else:
        figure.update_layout(coloraxis=dict(colorscale=RANK_SCALE, cmin=0, cmax=1, colorbar=rank_colorbar(landscape)))
    base_layout(figure, height=300 * m + 170, l=130, b=110, t=60)
    return figure


def parallel_figure(landscape: Landscape) -> go.Figure:
    coords = landscape.coords()
    bounds = landscape.coord_bounds()
    order = np.argsort(-landscape.losses)  # worst first, so the best lines are drawn on top
    dimensions = []
    for k, name in enumerate(landscape.names):
        dimension = dict(label=wrap(name), values=coords[order, k], range=list(bounds[k]))
        if landscape.log_scale[k]:
            decades = list(range(math.ceil(bounds[k][0]), math.floor(bounds[k][1]) + 1))
            dimension.update(tickvals=decades, ticktext=[f"1e{d}" for d in decades])
        dimensions.append(dimension)
    z_values, z_label = landscape.contour_values()
    dimensions.append(dict(label=z_label, values=z_values[order]))
    figure = go.Figure(
        go.Parcoords(
            dimensions=dimensions,
            line=dict(
                color=landscape.rank_fraction()[order],
                colorscale=RANK_SCALE,
                cmin=0,
                cmax=1,
                showscale=True,
                colorbar=rank_colorbar(landscape),
            ),
            labelfont=dict(size=14, color=TEXT),
            tickfont=dict(size=13, color=TEXT_SECONDARY),
            rangefont=dict(size=11, color=TEXT_SECONDARY),
            labelangle=0,
        )
    )
    base_layout(figure, height=560, l=80, r=40, t=110, b=40)
    return figure


def importances(landscape: Landscape) -> dict[str, float]:
    """Optuna's default (PED-ANOVA) importances, from a throwaway in-memory Study of the plotted Trials."""
    space = {
        name: optuna.distributions.FloatDistribution(lo, hi, log=log)
        for name, (lo, hi), log in zip(landscape.names, landscape.bounds, landscape.log_scale)
    }
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    study = optuna.create_study(direction="minimize")
    study.add_trials(
        optuna.trial.create_trial(params=dict(zip(landscape.names, row)), distributions=space, value=loss)
        for row, loss in zip(landscape.values.tolist(), landscape.losses.tolist())
    )
    return optuna.importance.get_param_importances(study)


def importance_figure(scores: dict[str, float]) -> go.Figure:
    names = list(scores)[::-1]  # largest at the top
    values = [scores[name] for name in names]
    figure = go.Figure(
        go.Bar(
            x=values,
            y=names,
            orientation="h",
            marker=dict(color=POINT, line=dict(width=0)),
            text=[f"{value:.3f}" for value in values],
            textposition="outside",
            textfont=dict(size=14, color=TEXT),
            cliponaxis=False,
            hovertemplate="%{y}: %{x:.3f}<extra></extra>",
            width=0.6,
        )
    )
    style_axis(figure.layout.xaxis, False).update(
        title_text="importance (sums to 1 over the parameters)", range=[0, max(values) * 1.18 or 1]
    )
    style_axis(figure.layout.yaxis, False).update(showgrid=False, ticks="", tickfont=dict(size=14, color=TEXT))
    base_layout(figure, height=110 + 70 * len(names), l=240, t=30, b=80)
    return figure


@dataclass(frozen=True)
class Pca:
    mean: np.ndarray
    std: np.ndarray
    components: np.ndarray  # (components, parameters), each row of unit length
    explained: np.ndarray  # share of total variance per component
    scores: np.ndarray  # (Trials, components)


def pca(landscape: Landscape) -> Pca:
    coords = landscape.coords()
    mean = coords.mean(axis=0)
    std = coords.std(axis=0)
    std[std == 0] = 1.0
    z = (coords - mean) / std
    _, singular, components = np.linalg.svd(z, full_matrices=False)
    for row in components:  # sign convention: each component's largest coefficient is positive
        if row[np.argmax(np.abs(row))] < 0:
            row *= -1
    variance = singular**2
    return Pca(mean, std, components, variance / variance.sum(), z @ components.T)


def pca_figure(landscape: Landscape, analysis: Pca) -> go.Figure:
    z_values, z_label = landscape.contour_values()
    pc1, pc2 = analysis.scores[:, 0], analysis.scores[:, 1]
    x_range = (pc1.min(), pc1.max())
    y_range = (pc2.min(), pc2.max())
    gx, gy, grid = interpolate(pc1, pc2, z_values, x_range, y_range)
    best = landscape.best
    figure = go.Figure()
    figure.add_trace(
        go.Contour(
            x=gx,
            y=gy,
            z=grid,
            colorscale=CONTOUR_SCALE,
            contours=dict(coloring="fill", showlines=True),
            line=dict(width=0.6, color="rgba(255,255,255,0.55)"),
            ncontours=16,
            connectgaps=False,
            colorbar=dict(title=dict(text=z_label, font=dict(size=14)), tickfont=TICK_FONT, len=0.8, thickness=16),
            hovertemplate=f"PC1 = %{{x:.2f}}<br>PC2 = %{{y:.2f}}<br>{z_label} ≈ %{{z:.3f}}<extra>interpolated</extra>",
        )
    )
    figure.add_trace(
        go.Scatter(
            x=pc1,
            y=pc2,
            mode="markers",
            name="Trial",
            marker=dict(size=5, color=TEXT, opacity=0.55),
            text=landscape.hover(),
            hovertemplate="%{text}<extra></extra>",
        )
    )
    figure.add_trace(best_marker(pc1[best], pc2[best], True, f"best (Trial {landscape.trial_numbers[best]})"))
    share = analysis.explained
    style_axis(figure.layout.xaxis, False).update(title_text=f"PC1 ({share[0]:.0%} of variance)")
    style_axis(figure.layout.yaxis, False).update(
        title_text=f"PC2 ({share[1]:.0%} of variance)", scaleanchor="x", scaleratio=1
    )
    base_layout(figure, height=680, t=60)
    return figure


def pca_equations(landscape: Landscape, analysis: Pca) -> str:
    """HTML: how each z is made from a parameter, then each component as a sum of z terms."""
    lines = ["<div class='equations'>", "<p>Each parameter is first standardised across the plotted Trials:</p>", "<ul>"]
    for name, log, mean, std in zip(landscape.names, landscape.log_scale, analysis.mean, analysis.std):
        inner = f"log<sub>10</sub>({html.escape(name)})" if log else html.escape(name)
        lines.append(
            f"<li><span class='math'>z<sub>{html.escape(name)}</sub> = ({inner} {'+' if mean < 0 else '−'} {abs(mean):.4g})"
            f" / {std:.4g}</span></li>"
        )
    lines += ["</ul>", "<p>The principal components, each a unit-length combination of those z values:</p>", "<ul>"]
    for k, (row, share) in enumerate(zip(analysis.components, analysis.explained), start=1):
        terms = []
        for coefficient, name in zip(row, landscape.names):
            sign = "−" if coefficient < 0 else "+"
            terms.append((sign, f"{abs(coefficient):.3f}·z<sub>{html.escape(name)}</sub>"))
        expression = ("−" if terms[0][0] == "−" else "") + terms[0][1]
        expression += "".join(f" {sign} {term}" for sign, term in terms[1:])
        emphasis = " class='plotted'" if k <= 2 else ""
        lines.append(
            f"<li{emphasis}><span class='math'>PC{k} = {expression}</span>"
            f"<span class='share'>{share:.1%} of variance</span></li>"
        )
    lines += ["</ul>", "</div>"]
    return "\n".join(lines)


# --- the page --------------------------------------------------------------------------------------

EXPLANATIONS = {
    "slice": (
        "Each dot is one Trial: its loss against one parameter, whatever the other parameters were.",
        "<p>Because the other parameters differ from dot to dot, most of the vertical spread at any one value "
        "comes from them, not from noise. The lower edge of the cloud of dots is a rough profile of the best "
        "loss reached at each value.</p>"
        "<p>A narrow, steep dip in that lower edge means the loss is sensitive to the parameter and the data pin "
        "it down. An edge that stays flat, or a floor spread over the whole range, means the loss hardly depends on "
        "it within these bounds: it is poorly identified. Two separate dips hint at separate local minima. "
        "Where dots are sparse, few Trials ran, so a high edge there may mean too few Trials rather than bad "
        "values; the sampler (TPE) spends most Trials near the good regions it has found. The x-axis spans the "
        "Fit's bounds, so a minimum pressed against either end of it suggests the bound is cutting it off. The star is the "
        "best Trial. Hover over a dot to see all of that Trial's values.</p>",
    ),
    "rank": (
        "Every pair of parameters: each dot is a Trial at its two values, coloured by its loss rank (darker = lower loss).",
        "<p>Colour shows a Trial's rank among the plotted Trials, not its loss, so a few very poor Trials do not "
        "wash out the scale; the colour bar gives the loss at each quarter of the ranking. The best Trials are "
        "drawn last, on top. Each axis spans the Fit's bounds, so empty areas are parts of the search space no "
        "Trial reached.</p>"
        "<p>Look at where the dark dots gather. A tight dark cluster is a well-defined minimum in that pair. A "
        "dark streak running diagonally means the two parameters trade off: raising one while lowering the other "
        "keeps the loss low, so the data constrain a combination of them rather than each one. Dark dots spread "
        "along an entire axis mean that parameter is unconstrained. Two separate dark clusters suggest two local "
        "minima. Each panel is a projection: Trials that sit together here can still differ in the other "
        "parameters.</p>",
    ),
    "contour": (
        "The same pairs, with {z_label} interpolated between Trials into filled contours (darker = lower loss).",
        "<p>Within each panel, {z_label} is interpolated linearly between the Trials' positions (in log<sub>10</sub> "
        "for log-scale parameters) and drawn only inside the area the Trials span. The logarithm keeps a few large "
        "losses from swamping the colours. Small dark dots are the Trials; the star is the best.</p>"
        "<p>Read this with care. Each panel flattens the whole parameter space onto two axes: Trials at almost "
        "the same point in this pair can have very different values of the other parameters, and so very different "
        "losses. The interpolation blends them and can draw valleys or ridges that are not really there. Trust "
        "features that many Trials support and that also show in the rank plot above; in sparse areas the "
        "contours are guesswork. The plot is most useful for the overall shape and orientation of the basin.</p>",
    ),
    "parallel": (
        "Each line is a Trial, crossing each parameter's axis at its value and ending at its loss (darker = lower loss).",
        "<p>Follow the dark lines. Where they bunch at one point on an axis, the good Trials agree on that "
        "parameter; where they fan out over the whole axis, the data leave it free. Between two neighbouring axes, "
        "dark lines that cross in an X show the two parameters trading off among good Trials; dark lines that stay "
        "parallel show them rising and falling together.</p>"
        "<p>Drag along any axis to select a range: only the Trials passing through it stay highlighted. For "
        "example, select the lowest values on the last axis to see which parameter values the best Trials share. "
        "Click the axis outside the selection to clear it. Log-scale parameters are shown as log<sub>10</sub> values, "
        "labelled 1e−3 and so on, and each axis spans the Fit's bounds.</p>",
    ),
    "importance": (
        "How much each parameter matters to the loss, by PED-ANOVA (Optuna's default); the values sum to 1.",
        "<p>PED-ANOVA compares where the best Trials (by default, the top 10% by loss) sit in each parameter's "
        "range with where all the Trials sit. A parameter whose good values are packed into a small part of its "
        "range scores high. A parameter whose good Trials are spread just like the rest scores near 0: within "
        "these bounds the loss says little about it. Only the ranking of losses enters, so it is the same with or "
        "without --log-loss.</p>"
        "<p>It is a summary. It does not say where the good values are (see the first plot) and it misses "
        "interactions, such as a trade-off between two parameters that are each loosely constrained alone; the "
        "pair plots and the PCA plot show those.</p>",
    ),
    "pca": (
        "The Trials projected onto the first two principal components of their standardised parameter values, "
        "with {z_label} interpolated into contours.",
        "<p>Each parameter is put on a common footing first: log<sub>10</sub> for log-scale parameters, then "
        "centred and divided by its spread across the plotted Trials, giving the z values defined below. PCA then "
        "finds the perpendicular directions, combinations of the z values, along which the Trials are spread "
        "widest: PC1 the widest, PC2 the next, and so on. Each one's share of the total variance is shown with its "
        "equation. Both axes are drawn to the same scale.</p>"
        "<p>PCA looks only at where Trials were placed, not at their losses, so these are the directions the "
        "sampler explored most; with TPE they tend to follow the shape of the good region. Read a component from "
        "its equation: large coefficients of the same sign mean those parameters move together along it, "
        "opposite signs mean they trade off. If the loss changes steeply along one component and hardly at all "
        "along another, the first is a combination the data pin down and the second a flat valley they do not. "
        "The plane hides the remaining components, so the caution for the pair contours applies here too.</p>",
    ),
}

STYLE = """
:root { color-scheme: light; }
body { margin: 0; background: #f6f6f6; color: #191919;
       font: 16px/1.55 system-ui, -apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; }
main { max-width: 1180px; margin: 0 auto; padding: 32px 24px 64px; }
h1 { font-size: 28px; margin: 0 0 12px; }
h2 { font-size: 21px; margin: 0 0 4px; }
.notes p { margin: 4px 0; color: #333; }
section { background: #fff; border: 1px solid #dcdcdc; border-radius: 8px; padding: 20px 24px 16px; margin-top: 28px; }
details { margin-top: 10px; border-top: 1px solid #e3e3e3; padding-top: 10px; }
summary { cursor: pointer; font-size: 15.5px; color: #191919; }
summary::marker { color: #1b64be; }
details[open] summary { margin-bottom: 6px; }
details p { margin: 8px 0; color: #333; max-width: 900px; }
.equations { margin-top: 12px; }
.equations ul { list-style: none; padding-left: 0; margin: 6px 0 14px; }
.equations li { padding: 4px 0; display: flex; gap: 18px; flex-wrap: wrap; align-items: baseline; }
.equations li.plotted .math { font-weight: 600; }
.math { font-family: 'STIX Two Math', 'Cambria Math', Georgia, serif; font-size: 17px; }
.share { color: #555; font-size: 14px; }
"""


def section(heading: str, figure: go.Figure | None, key: str, include_plotlyjs: bool, extra: str = "", **fill) -> str:
    summary, detail = EXPLANATIONS[key]
    summary = summary.format(**fill)
    detail = detail.format(**fill)
    plot = "" if figure is None else figure.to_html(full_html=False, include_plotlyjs=include_plotlyjs, config=PLOTLY_CONFIG)
    return (
        f"<section>\n<h2>{html.escape(heading)}</h2>\n{plot}\n{extra}\n"
        f"<details><summary>{summary}</summary>\n{detail}\n</details>\n</section>"
    )


def write_html(spec: FitSpec, landscape: Landscape, evaluator_id: str, out: Path) -> None:
    """One self-contained page: plotly.js is inlined once, so it opens offline."""
    best = landscape.best
    best_params = ", ".join(f"{name} = {value:.4g}" for name, value in zip(landscape.names, landscape.values[best]))
    notes = [
        f"{landscape.plotted} complete Trial(s) scored by evaluator {evaluator_id}.",
        f"Best: Trial {landscape.trial_numbers[best]}, loss {landscape.losses[best]:.6g} ({best_params}).",
    ]
    if landscape.out_of_bounds:
        notes.append(
            "Left out, outside the current bounds or Fit parameters: "
            f"Trials {fit_status.format_numbers(landscape.out_of_bounds)}."
        )
    notes.append("Click a heading's caption to expand an explanation of the plot. Hover over a point for its Trial.")
    _, z_label = landscape.contour_values()
    fill = dict(z_label=z_label)
    sections = [section("Loss against each parameter", slice_figure(landscape), "slice", True, **fill)]
    if len(landscape.names) >= 2:
        analysis = pca(landscape)
        sections += [
            section("Pairs of parameters, coloured by loss rank", corner_figure(landscape, contour=False), "rank", False, **fill),
            section("Pairs of parameters: interpolated loss", corner_figure(landscape, contour=True), "contour", False, **fill),
            section("Parameter values of each Trial", parallel_figure(landscape), "parallel", False, **fill),
            section("Parameter importances", importance_figure(importances(landscape)), "importance", False, **fill),
            section(
                "Principal components of the parameters",
                pca_figure(landscape, analysis),
                "pca",
                False,
                extra=pca_equations(landscape, analysis),
                **fill,
            ),
        ]
    title = html.escape(f"Loss landscape: {spec.name}")
    page = (
        f"<!DOCTYPE html>\n<html lang='en'><head><meta charset='utf-8'>"
        f"<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<title>{title}</title>\n<style>{STYLE}</style></head>\n<body><main>\n<h1>{title}</h1>\n"
        "<div class='notes'>" + "".join(f"<p>{html.escape(note)}</p>" for note in notes) + "</div>\n"
        + "\n".join(sections)
        + "\n</main></body></html>\n"
    )
    out.write_text(page)
