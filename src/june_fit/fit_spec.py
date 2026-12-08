"""FitSpec: load and check a fit.yaml.

All load checks run before any error is raised, so the user sees every problem at once.
"""

from __future__ import annotations

import hashlib
import json
import shlex
import string
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from june_fit.fit_paths import FitPaths

BUILT_INS = frozenset({"trial_dir", "config_dir", "seed", "trial_id", "result_path"})
REQUIRED_KEYS = ("name", "templates", "render_glob", "seed", "params", "run", "evaluate")
OPTIONAL_KEYS = (
    "run_vars",
    "workdir",
    "trial_root",
    "execution",
    "minimiser",
    "max_retries",
    "circuit_breaker",
    "allow_template_dir_refs",
    "model_version_command",
)
SCALES = ("linear", "log")
TYPES = ("float", "int")


class FitSpecError(Exception):
    """fit.yaml failed one or more load checks; each problem is one line."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("fit.yaml invalid:\n  " + "\n  ".join(problems))


@dataclass(frozen=True)
class FitParameter:
    name: str
    lower: float
    upper: float
    initial: float
    scale: str = "linear"
    type: str = "float"


@dataclass(frozen=True)
class Execution:
    backend: str = "local"
    max_concurrent: int = 1
    poll_interval: float = 30.0


@dataclass(frozen=True)
class Minimiser:
    sampler: str = "GPSampler"
    sampler_kwargs: dict[str, Any] = field(default_factory=dict)
    n_trials: int | None = None
    max_hours: float | None = None


@dataclass(frozen=True)
class FitSpec:
    path: Path
    name: str
    paths: FitPaths
    render_glob: tuple[str, ...]
    seed: int
    parameters: dict[str, FitParameter]
    run_vars: dict[str, Any]
    run: str
    evaluate: str
    allow_template_dir_refs: bool = False
    execution: Execution = field(default_factory=Execution)
    minimiser: Minimiser = field(default_factory=Minimiser)
    model_version_command: str | None = None
    max_retries: int = 2
    circuit_breaker: int = 3
    raw: dict[str, Any] = field(repr=False, default_factory=dict)

    def command_placeholders(self) -> set[str]:
        """Names used as placeholders in the run and evaluate commands."""
        return command_placeholders(self.run) | command_placeholders(self.evaluate)

    def initial_values(self) -> dict[str, float]:
        return {name: parameter.initial for name, parameter in self.parameters.items()}

    def spec_hash(self) -> str:
        """Identifies the fitting problem, so resume is refused if it changes.

        Covers Fit parameter names, bounds, scale and type; template dir contents; render_glob;
        run command; run_vars; seed. Not initial values, budgets, evaluator or model version.
        """
        problem = {
            "params": {
                name: [parameter.lower, parameter.upper, parameter.scale, parameter.type]
                for name, parameter in sorted(self.parameters.items())
            },
            "render_glob": list(self.render_glob),
            "run": self.run,
            "run_vars": self.run_vars,
            "seed": self.seed,
        }
        digest = hashlib.sha256(json.dumps(problem, sort_keys=True, default=str).encode())
        for path in sorted(self.paths.template_dir.rglob("*")):
            if path.is_file():
                content = path.read_bytes()
                digest.update(f"\0{path.relative_to(self.paths.template_dir).as_posix()}\0{len(content)}\0".encode())
                digest.update(content)
        return digest.hexdigest()[:16]


def load(path: str | Path) -> FitSpec:
    """Read fit.yaml, run every load check and return the spec, or raise FitSpecError."""
    path = Path(path).resolve()
    try:
        raw = yaml.safe_load(path.read_text())
    except (OSError, yaml.YAMLError) as error:
        raise FitSpecError([f"cannot read {path}: {error}"]) from error
    if not isinstance(raw, dict):
        raise FitSpecError(["fit.yaml must be a mapping"])

    problems = [f"missing required key '{key}'" for key in REQUIRED_KEYS if key not in raw]
    problems += [f"unknown key '{key}'" for key in raw if key not in REQUIRED_KEYS + OPTIONAL_KEYS]
    base = path.parent

    name = raw.get("name")
    if "name" in raw and not (isinstance(name, str) and name):
        problems.append("name must be a non-empty string")

    seed = raw.get("seed")
    if "seed" in raw and (not is_integer(seed) or seed == 0):
        problems.append(f"seed must be a non-zero integer, got {seed!r}")

    parameters, parameter_problems = check_parameters(raw.get("params", {}))
    problems += parameter_problems

    run_vars = raw.get("run_vars") or {}
    if not isinstance(run_vars, dict):
        problems.append("run_vars must be a mapping")
        run_vars = {}
    for variable in run_vars:
        if not str(variable).isidentifier():
            problems.append(f"run_var '{variable}': not a valid identifier")
        if variable in BUILT_INS:
            problems.append(f"run_var '{variable}': clashes with built-in")
        if variable in parameters:
            problems.append(f"'{variable}': declared as both a Fit parameter and a run_var")

    allow_template_dir_refs = raw.get("allow_template_dir_refs", False)
    if not isinstance(allow_template_dir_refs, bool):
        problems.append(f"allow_template_dir_refs must be true or false, got {allow_template_dir_refs!r}")

    for key in ("run", "evaluate"):
        if key in raw:
            problems += check_command(key, raw[key], BUILT_INS | set(run_vars))
    problems += check_result_path(raw.get("evaluate"))

    paths, path_problems = FitPaths.from_raw(base, raw)
    problems += path_problems
    template_dir = paths.template_dir
    if "templates" in raw and not template_dir.is_dir():
        problems.append(f"template dir does not exist: {template_dir}")

    render_glob = raw.get("render_glob")
    if "render_glob" in raw:
        if not (isinstance(render_glob, list) and render_glob and all(isinstance(p, str) for p in render_glob)):
            problems.append("render_glob must be a non-empty list of glob patterns")
            render_glob = []
        elif template_dir.is_dir():
            for pattern in render_glob:
                if not any(path.is_file() for path in template_dir.glob(pattern)):
                    problems.append(f"render_glob '{pattern}' matches no file in {template_dir}")

    execution, execution_problems = check_execution(raw.get("execution") or {})
    minimiser, minimiser_problems = check_minimiser(raw.get("minimiser") or {})
    problems += execution_problems + minimiser_problems

    max_retries = raw.get("max_retries", 2)
    if not (is_integer(max_retries) and max_retries >= 0):
        problems.append(f"max_retries must be a non-negative integer, got {max_retries!r}")
    circuit_breaker = raw.get("circuit_breaker", 3)
    if not (is_integer(circuit_breaker) and circuit_breaker >= 1):
        problems.append(f"circuit_breaker must be a positive integer (failures in a row), got {circuit_breaker!r}")

    model_version_command = raw.get("model_version_command")
    if model_version_command is not None and not (isinstance(model_version_command, str) and model_version_command.strip()):
        problems.append("model_version_command must be a non-empty command string")

    if problems:
        raise FitSpecError(problems)

    return FitSpec(
        path=path,
        name=name,
        paths=paths,
        render_glob=tuple(render_glob),
        seed=seed,
        parameters=parameters,
        run_vars=dict(run_vars),
        run=raw["run"],
        evaluate=raw["evaluate"],
        allow_template_dir_refs=allow_template_dir_refs,
        execution=execution,
        minimiser=minimiser,
        max_retries=max_retries,
        circuit_breaker=circuit_breaker,
        model_version_command=model_version_command,
        raw=raw,
    )


def is_integer(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def check_parameters(declarations: Any) -> tuple[dict[str, FitParameter], list[str]]:
    if not isinstance(declarations, dict) or not declarations:
        return {}, ["params must be a non-empty mapping of Fit parameters"]
    parameters, problems = {}, []
    for name, declaration in declarations.items():
        prefix = f"param '{name}'"
        if not str(name).isidentifier():
            problems.append(f"{prefix}: not a valid identifier")
        if name in BUILT_INS:
            problems.append(f"{prefix}: clashes with built-in")
        if not isinstance(declaration, dict):
            problems.append(f"{prefix}: must be a mapping with bounds and initial")
            continue
        unknown = set(declaration) - {"bounds", "initial", "scale", "type"}
        problems += [f"{prefix}: unknown field '{key}'" for key in sorted(unknown)]
        bounds, initial = declaration.get("bounds"), declaration.get("initial")
        scale, kind = declaration.get("scale", "linear"), declaration.get("type", "float")
        if scale not in SCALES:
            problems.append(f"{prefix}: scale must be linear or log, got {scale!r}")
        if kind not in TYPES:
            problems.append(f"{prefix}: type must be float or int, got {kind!r}")
        if not (isinstance(bounds, list) and len(bounds) == 2 and all(map(is_number, bounds))):
            problems.append(f"{prefix}: bounds must be [lower, upper] numbers")
            continue
        if not is_number(initial):
            problems.append(f"{prefix}: initial must be a number")
            continue
        lower, upper = bounds
        if not lower < upper:
            problems.append(f"{prefix}: lower bound must be below upper, got {bounds}")
        if scale == "log" and lower <= 0:
            problems.append(f"{prefix}: log scale needs lower bound > 0, got {lower}")
        if not lower <= initial <= upper:
            problems.append(f"{prefix}: initial {initial} outside {bounds}")
        if kind == "int":
            if not all(map(is_integer, bounds)):
                problems.append(f"{prefix}: int parameter needs integer bounds, got {bounds}")
            if not is_integer(initial):
                problems.append(f"{prefix}: int parameter needs integer initial, got {initial}")
        parameters[name] = FitParameter(name, lower, upper, initial, scale, kind)
    return parameters, problems


BACKENDS = ("local",)


def check_execution(block: Any) -> tuple[Execution, list[str]]:
    if not isinstance(block, dict):
        return Execution(), ["execution must be a mapping"]
    problems = [f"execution: unknown field '{key}'" for key in sorted(set(block) - {"backend", "max_concurrent", "poll_interval"})]
    backend = block.get("backend", "local")
    max_concurrent = block.get("max_concurrent", 1)
    poll_interval = block.get("poll_interval", 30.0)
    if backend not in BACKENDS:
        problems.append(f"execution.backend must be one of {list(BACKENDS)}, got {backend!r}")
    if not (is_integer(max_concurrent) and max_concurrent >= 1):
        problems.append(f"execution.max_concurrent must be a positive integer, got {max_concurrent!r}")
    if not (is_number(poll_interval) and poll_interval > 0):
        problems.append(f"execution.poll_interval must be a positive number of seconds, got {poll_interval!r}")
    return Execution(backend, max_concurrent, poll_interval), problems


def check_minimiser(block: Any) -> tuple[Minimiser, list[str]]:
    if not isinstance(block, dict):
        return Minimiser(), ["minimiser must be a mapping"]
    known = {"sampler", "sampler_kwargs", "n_trials", "max_hours"}
    problems = [f"minimiser: unknown field '{key}'" for key in sorted(set(block) - known)]
    sampler = block.get("sampler", "GPSampler")
    sampler_kwargs = block.get("sampler_kwargs") or {}
    n_trials, max_hours = block.get("n_trials"), block.get("max_hours")
    if not (isinstance(sampler, str) and sampler.isidentifier()):
        problems.append(f"minimiser.sampler must be an Optuna sampler class name, got {sampler!r}")
    if not isinstance(sampler_kwargs, dict):
        problems.append("minimiser.sampler_kwargs must be a mapping")
        sampler_kwargs = {}
    if n_trials is not None and not (is_integer(n_trials) and n_trials >= 1):
        problems.append(f"minimiser.n_trials must be a positive integer, got {n_trials!r}")
    if max_hours is not None and not (is_number(max_hours) and max_hours > 0):
        problems.append(f"minimiser.max_hours must be a positive number, got {max_hours!r}")
    return Minimiser(sampler, dict(sampler_kwargs), n_trials, max_hours), problems


def check_command(key: str, command: Any, allowed: set[str]) -> list[str]:
    """A command must split into words (balanced quotes) and may only use {name} placeholders naming built-ins and run_vars."""
    if not isinstance(command, str) or not command.strip():
        return [f"{key}: must be a non-empty command string"]
    try:
        used = command_placeholders(command)
    except ValueError as error:
        return [f"{key}: malformed placeholder: {error}"]
    try:
        shlex.split(command)
    except ValueError as error:
        return [f"{key}: cannot split into words: {error}"]
    if "" in used:
        return [f"{key}: empty placeholder '{{}}' not allowed; name a built-in or run_var"]
    if unknown := used - allowed:
        return [f"{key}: unknown placeholder(s) {sorted(unknown)}; allowed {sorted(allowed)}"]
    return []


def check_result_path(evaluate: Any) -> list[str]:
    """The evaluator must write where it is told, so a rescore can put its result beside the original."""
    if not isinstance(evaluate, str):
        return []
    try:
        used = command_placeholders(evaluate)
    except ValueError:
        return []  # reported by check_command
    if "result_path" in used:
        return []
    return ["evaluate: must write its result to {result_path}, not a fixed path, so rescore never overwrites it"]


def command_placeholders(command: str) -> set[str]:
    """Names used as {name} placeholders in a command; raises ValueError if malformed."""
    fields = [field for _, field, _, _ in string.Formatter().parse(command) if field is not None]
    return {field.split(".")[0].split("[")[0] for field in fields}
