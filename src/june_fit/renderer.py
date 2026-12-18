"""Renderer: turn a template dir plus values into a self-contained config dir.

Files matched by the spec's render_glob (patterns relative to the template dir root,
as for Path.glob) are rendered with Jinja2 under StrictUndefined; every other file is
copied byte for byte. Rendered files are checked (YAML parse, leak guard) and every
declaration must be used; the result is hashed (config_hash). Output is built in a staging dir beside out_dir and renamed into
place, so a failed render never leaves partial configs; a non-empty out_dir is refused. An out_dir
inside the template dir is always refused, and one inside trial_root unless the fit itself owns it.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import jinja2
import jinja2.meta
import yaml

from june_fit.fit_spec import FitSpec, is_integer, is_number
from june_fit.trial_dir import TrialDir

if TYPE_CHECKING:
    from june_fit.trial_store import TrialRecord


class RenderError(Exception):
    """Rendering failed; no output dir was left behind."""


@dataclass(frozen=True)
class RenderReport:
    config_dir: Path
    rendered_files: tuple[Path, ...]
    copied_files: tuple[Path, ...]
    config_hash: str


@dataclass(frozen=True)
class RenderTarget:
    """Where a render goes and the built-ins its templates see. Build one only with a constructor below.

    fit_owned: out_dir is one the fit manages itself, so it may lie inside trial_root.
    """

    out_dir: Path
    builtins: dict[str, Any]
    fit_owned: bool

    @classmethod
    def trial(cls, spec: FitSpec, trial_dir: TrialDir, seed: int) -> RenderTarget:
        """A Trial's own render, into its config dir, with its own seed."""
        return cls.fit_owned_in(trial_dir, seed, trial_dir.name)

    @classmethod
    def validate(cls, spec: FitSpec, scratch: Path) -> RenderTarget:
        """`validate`'s throwaway render, laid out as a Trial dir at scratch."""
        return cls.fit_owned_in(TrialDir(scratch), spec.trial_seed(1), "validate")

    @classmethod
    def by_hand(cls, spec: FitSpec, out_dir: Path) -> RenderTarget:
        """A render by hand: out_dir stands in for config_dir and trial_dir, so a hand run writes beside its configs."""
        return cls.hand_rendered(out_dir, spec.seed, "render")

    @classmethod
    def replay(cls, spec: FitSpec, trial: TrialRecord, out_dir: Path) -> RenderTarget:
        """As by_hand, with the Trial's seed and trial_id; the spec must be the one the Trial ran with."""
        if trial.spec_hash is not None and trial.spec_hash != spec.spec_hash():
            raise RenderError(
                f"Trial {trial.trial_number} ran with spec hash {trial.spec_hash}, but {spec.path} now hashes to "
                f"{spec.spec_hash()}: Fit parameters, templates, render_glob, run command, run_vars, seed or "
                "seed_policy changed, so the output would not be the config the Trial ran"
            )
        return cls.hand_rendered(out_dir, trial.seed, TrialDir.of(spec, trial.trial_number).name)

    @classmethod
    def as_trial(cls, trial_dir: TrialDir, seed: int, out_dir: Path) -> RenderTarget:
        """What a Trial's own render would hold, written to out_dir instead: for comparing with what it ran."""
        return cls(out_dir, cls.fit_owned_in(trial_dir, seed, trial_dir.name).builtins, fit_owned=False)

    @classmethod
    def fit_owned_in(cls, trial_dir: TrialDir, seed: int, trial_id: str) -> RenderTarget:
        builtins = {
            "trial_dir": str(trial_dir.path),
            "config_dir": str(trial_dir.config_dir),
            "seed": seed,
            "trial_id": trial_id,
            "result_path": str(trial_dir.result),
        }
        return cls(trial_dir.config_dir, builtins, fit_owned=True)

    @classmethod
    def hand_rendered(cls, out_dir: Path, seed: int, trial_id: str) -> RenderTarget:
        builtins = {
            "trial_dir": str(out_dir),
            "config_dir": str(out_dir),
            "seed": seed,
            "trial_id": trial_id,
            "result_path": str(TrialDir(out_dir).result),
        }
        return cls(out_dir, builtins, fit_owned=False)


def render(spec: FitSpec, values: dict[str, Any], target: RenderTarget) -> RenderReport:
    """Render spec's templates with values and target's built-ins into target.out_dir (absent or empty)."""
    check_values(spec, values)
    out_dir = Path(target.out_dir).resolve()
    refusal = spec.paths.write_refusal(out_dir, target.fit_owned)
    if refusal is not None:
        raise RenderError(refusal)
    if out_dir.exists() and not out_dir.is_dir():
        raise RenderError(f"output path is not a dir: {out_dir}")
    if is_non_empty_dir(out_dir):
        raise RenderError(f"output dir is not empty: {out_dir}; remove it first")
    out_dir.parent.mkdir(parents=True, exist_ok=True)

    context = {**spec.run_vars, **values, **target.builtins}
    staging = Path(tempfile.mkdtemp(prefix=f".{out_dir.name}.staging-", dir=out_dir.parent))
    try:
        rendered, copied = write_tree(spec, context, staging)
        digest = config_hash(staging)
        swap_into_place(staging, out_dir)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return RenderReport(out_dir, rendered, copied, digest)


def is_non_empty_dir(path: Path) -> bool:
    """Whether path is a dir holding anything; an unreadable dir is a RenderError."""
    try:
        return path.is_dir() and any(path.iterdir())
    except OSError as error:
        raise RenderError(f"cannot read output dir {path}: {error}") from error


def swap_into_place(staging: Path, out_dir: Path) -> None:
    """Rename staging to out_dir, which must be absent or empty."""
    if out_dir.exists():
        if is_non_empty_dir(out_dir):
            raise RenderError(f"output dir became non-empty while rendering: {out_dir}")
        out_dir.rmdir()
    os.rename(staging, out_dir)


def config_hash(config_dir: Path) -> str:
    """SHA-256 over the dir's files in sorted relative-path order: path, size, then bytes."""
    digest = hashlib.sha256()
    files = sorted((path.relative_to(config_dir).as_posix(), path) for path in config_dir.rglob("*") if path.is_file())
    for relative_path, path in files:
        data = path.read_bytes()
        digest.update(f"{relative_path}\0{len(data)}\0".encode())
        digest.update(data)
    return digest.hexdigest()


def check_values(spec: FitSpec, values: dict[str, Any]) -> None:
    """Values must name every Fit parameter, no others, each of the right type and within bounds."""
    problems = []
    if missing := set(spec.parameters) - set(values):
        problems.append(f"missing value(s) {sorted(missing)}")
    if unknown := set(values) - set(spec.parameters):
        problems.append(f"unknown value(s) {sorted(unknown)}")
    for name, value in values.items():
        parameter = spec.parameters.get(name)
        if parameter is None:
            continue
        if parameter.type == "int" and not is_integer(value):
            problems.append(f"{name}={value!r} must be an integer")
        elif not is_number(value):
            problems.append(f"{name}={value!r} must be a number")
        elif not parameter.lower <= value <= parameter.upper:
            problems.append(f"{name}={value} outside [{parameter.lower}, {parameter.upper}]")
    if problems:
        raise RenderError("bad parameter values: " + "; ".join(problems))


DATE_FORMATS = ("%Y-%m-%d", "%Y-%m-%d %H:%M")


def shift_days(date: str, days: int) -> str:
    """Jinja filter: add whole days to a 'YYYY-MM-DD' or 'YYYY-MM-DD HH:MM' string, keeping its format."""
    if not is_integer(days):
        raise jinja2.exceptions.FilterArgumentError(f"shift_days needs an integer number of days, got {days!r}")
    for date_format in DATE_FORMATS:
        try:
            parsed = datetime.strptime(date, date_format)
        except (TypeError, ValueError):
            continue
        return (parsed + timedelta(days=days)).strftime(date_format)
    raise jinja2.exceptions.FilterArgumentError(
        f"shift_days needs a 'YYYY-MM-DD' or 'YYYY-MM-DD HH:MM' string, got {date!r}"
    )


def write_tree(spec: FitSpec, context: dict[str, Any], destination: Path) -> tuple[tuple[Path, ...], tuple[Path, ...]]:
    environment = jinja2.Environment(undefined=jinja2.StrictUndefined, keep_trailing_newline=True, autoescape=False)
    environment.filters["shift_days"] = shift_days
    to_render = {
        path.relative_to(spec.paths.template_dir)
        for pattern in spec.render_glob
        for path in spec.paths.template_dir.glob(pattern)
        if path.is_file()
    }
    leak_pattern = template_dir_reference_pattern(spec)
    rendered, copied, used = [], [], set()
    for source in sorted(path for path in spec.paths.template_dir.rglob("*") if path.is_file()):
        relative_path = source.relative_to(spec.paths.template_dir)
        target = destination / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        if relative_path in to_render:
            text, names = render_file(environment, source, relative_path, context)
            check_yaml(relative_path, text)
            if not spec.allow_template_dir_refs:
                check_leaks(leak_pattern, relative_path, text)
            target.write_text(text)
            rendered.append(relative_path)
            used |= names
        else:
            shutil.copy2(source, target)
            copied.append(relative_path)
    check_unused(spec, used)
    return tuple(rendered), tuple(copied)


YAML_SUFFIXES = (".yaml", ".yml")


def check_yaml(relative_path: Path, text: str) -> None:
    """A rendered .yaml/.yml file must parse; errors name file and line."""
    if relative_path.suffix not in YAML_SUFFIXES:
        return
    try:
        yaml.safe_load(text)
    except yaml.YAMLError as error:
        mark = getattr(error, "problem_mark", None) or getattr(error, "context_mark", None)
        location = f"{relative_path}:{mark.line + 1}" if mark else str(relative_path)
        problem = getattr(error, "problem", None) or str(error)
        raise RenderError(f"{location}: rendered YAML does not parse: {problem}") from error


# A path starts at a line start or after a delimiter;
# it ends at a separator, a quote, whitespace or the end of the line.
PATH_START = r"(?:^|(?<=[\s\"'=:,\[(]))"
PATH_END = r"(?=[/\\\s\"']|$)"


def template_dir_reference_pattern(spec: FitSpec) -> re.Pattern[str]:
    """Matches a reference to the template dir in rendered text.

    The absolute path matches anywhere; the workdir-relative path only where a path starts
    (start of line, or after whitespace, a quote or =:,[( ), optionally behind ./.
    """
    alternatives = [re.escape(str(spec.paths.template_dir))]
    relative = os.path.relpath(spec.paths.template_dir, spec.paths.workdir)
    if relative != ".":
        alternatives.append(PATH_START + r"(?:\./)?" + re.escape(relative))
    return re.compile("(?:" + "|".join(alternatives) + ")" + PATH_END, re.MULTILINE)


def check_leaks(pattern: re.Pattern[str], relative_path: Path, text: str) -> None:
    """Rendered text must not point back at the template dir; errors name file and line."""
    if match := pattern.search(text):
        line = text.count("\n", 0, match.start()) + 1
        raise RenderError(
            f"{relative_path}:{line}: refers to the template dir ({match.group(0)!r}); "
            "use {{ config_dir }}, or set allow_template_dir_refs: true"
        )


def check_unused(spec: FitSpec, used_in_templates: set[str]) -> None:
    """Every Fit parameter must appear in a rendered template; every run_var there or in a command."""
    problems = []
    if unused := set(spec.parameters) - used_in_templates:
        problems.append(f"declared but unused Fit parameter(s) {sorted(unused)}")
    if unused := set(spec.run_vars) - used_in_templates - spec.command_placeholders():
        problems.append(f"declared but unused run_var(s) {sorted(unused)}")
    if problems:
        raise RenderError("; ".join(problems) + "; use them or remove them")


def render_file(
    environment: jinja2.Environment, source: Path, relative_path: Path, context: dict[str, Any]
) -> tuple[str, set[str]]:
    """Render one template; return its text and the names it uses."""
    try:
        text = source.read_text(encoding="utf-8")
    except UnicodeDecodeError as error:
        raise RenderError(f"{relative_path}: not UTF-8 text; remove it from render_glob") from error
    try:
        tree = environment.parse(text)
    except jinja2.TemplateSyntaxError as error:
        raise RenderError(f"{relative_path}:{error.lineno}: template syntax error: {error.message}") from error
    used = jinja2.meta.find_undeclared_variables(tree)
    if undeclared := used - set(context):
        raise RenderError(
            f"{relative_path}: undeclared placeholder(s) {sorted(undeclared)}; "
            "declare them as Fit parameters or run_vars"
        )
    try:
        return environment.from_string(tree).render(context), used
    except jinja2.UndefinedError as error:
        raise RenderError(f"{relative_path}: {error.message}") from error
    except jinja2.TemplateError as error:
        raise RenderError(f"{relative_path}: {error}") from error
    except Exception as error:  # raised by an expression for these values, e.g. 1 / (beta - 0.5)
        raise RenderError(f"{relative_path}: {type(error).__name__}: {error}") from error
