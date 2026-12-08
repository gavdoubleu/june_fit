"""Renderer: turn a template dir plus values into a self-contained config dir.

Files matched by the spec's render_glob (patterns relative to the template dir root,
as for Path.glob) are rendered with Jinja2 under StrictUndefined; every other file is
copied byte for byte. Rendered files are checked (YAML parse, leak guard) and every
declaration must be used; the result is hashed (config_hash). Output is built in a staging dir beside out_dir and renamed into
place, so a failed render never leaves partial configs. With replace, a non-empty out_dir is swapped
out only once the new render has succeeded; an out_dir holding the fit's own files is refused.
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
from typing import Any

import jinja2
import jinja2.meta
import yaml

from june_fit.fit_spec import FitSpec, is_integer, is_number


class RenderError(Exception):
    """Rendering failed; no output dir was left behind."""


@dataclass(frozen=True)
class RenderReport:
    config_dir: Path
    rendered_files: tuple[Path, ...]
    copied_files: tuple[Path, ...]
    config_hash: str


def render(
    spec: FitSpec, values: dict[str, Any], builtins: dict[str, Any], out_dir: Path, replace: bool = False
) -> RenderReport:
    """Render spec's templates with values and builtins into out_dir (absent or empty, or any dir if replace)."""
    check_values(spec, values)
    out_dir = Path(out_dir).resolve()
    if out_dir.exists() and not out_dir.is_dir():
        raise RenderError(f"output path is not a dir: {out_dir}")
    if is_non_empty_dir(out_dir):
        if not replace:
            raise RenderError(f"output dir is not empty: {out_dir}")
        check_replaceable(spec, out_dir)
    out_dir.parent.mkdir(parents=True, exist_ok=True)

    context = {**spec.run_vars, **values, **builtins}
    staging = Path(tempfile.mkdtemp(prefix=f".{out_dir.name}.staging-", dir=out_dir.parent))
    try:
        rendered, copied = write_tree(spec, context, staging)
        digest = config_hash(staging)
        swap_into_place(staging, out_dir, replace)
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


def check_replaceable(spec: FitSpec, out_dir: Path) -> None:
    """Refuse to replace a dir that is, or holds, the fit file, template dir, workdir or trial_root, or is in trial_root."""
    protected = {"fit file": spec.path, "template dir": spec.template_dir, "workdir": spec.workdir, "trial_root": spec.trial_root}
    for label, path in protected.items():
        if path.resolve().is_relative_to(out_dir):
            raise RenderError(f"refusing to replace {out_dir}: it holds the fit's {label} {path}")
    if out_dir.is_relative_to(spec.trial_root.resolve()):
        raise RenderError(f"refusing to replace {out_dir}: it is inside trial_root {spec.trial_root}")


def swap_into_place(staging: Path, out_dir: Path, replace: bool) -> None:
    """Rename staging to out_dir; with replace, a non-empty out_dir is moved aside first and removed after."""
    if not out_dir.exists():
        os.rename(staging, out_dir)
        return
    if not is_non_empty_dir(out_dir):
        out_dir.rmdir()
        os.rename(staging, out_dir)
        return
    if not replace:
        raise RenderError(f"output dir became non-empty while rendering: {out_dir}")
    old = Path(tempfile.mkdtemp(prefix=f".{out_dir.name}.old-", dir=out_dir.parent))
    os.rename(out_dir, old / out_dir.name)
    try:
        os.rename(staging, out_dir)
    except BaseException:
        os.rename(old / out_dir.name, out_dir)
        shutil.rmtree(old, ignore_errors=True)
        raise
    try:
        shutil.rmtree(old)
    except OSError as error:
        raise RenderError(f"configs written to {out_dir}, but the replaced dir was left at {old}: {error}") from error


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
        path.relative_to(spec.template_dir)
        for pattern in spec.render_glob
        for path in spec.template_dir.glob(pattern)
        if path.is_file()
    }
    leak_pattern = template_dir_reference_pattern(spec)
    rendered, copied, used = [], [], set()
    for source in sorted(path for path in spec.template_dir.rglob("*") if path.is_file()):
        relative_path = source.relative_to(spec.template_dir)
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
    alternatives = [re.escape(str(spec.template_dir))]
    relative = os.path.relpath(spec.template_dir, spec.workdir)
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
