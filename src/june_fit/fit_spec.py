"""FitSpec: load and check a fit.yaml.

All load checks run before any error is raised, so the user sees every problem at once.
"""

from __future__ import annotations

import hashlib
import json
import re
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
    "rescore_execution",
    "minimiser",
    "max_retries",
    "circuit_breaker",
    "allow_template_dir_refs",
    "model_version_command",
    "seed_policy",
    "cleanup",
)
SEED_POLICIES = ("fixed", "per_trial")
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
class SlurmSettings:
    """The execution.slurm block. Passed to sbatch as flags only (backends.sbatch_flags), never as #SBATCH lines."""

    time: str
    partition: str | None = None
    qos: str | None = None
    account: str | None = None
    nodes: int | None = None
    ntasks: int | None = None
    cpus_per_task: int | None = None
    mem: str | int | None = None
    extra_args: tuple[str, ...] = ()


@dataclass(frozen=True)
class Execution:
    backend: str = "local"
    max_concurrent: int = 1
    poll_interval: float = 30.0
    slurm: SlurmSettings | None = None
    smoke_run_alone: bool = True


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
    rescore_execution: Execution | None = None
    minimiser: Minimiser = field(default_factory=Minimiser)
    model_version_command: str | None = None
    max_retries: int = 2
    circuit_breaker: int = 3
    seed_policy: str = "fixed"
    cleanup: str | None = None
    raw: dict[str, Any] = field(repr=False, default_factory=dict)

    def command_placeholders(self) -> set[str]:
        """Names used as placeholders in the run, evaluate and cleanup commands."""
        used = command_placeholders(self.run) | command_placeholders(self.evaluate)
        return used if self.cleanup is None else used | command_placeholders(self.cleanup)

    def rescore_with(self) -> Execution:
        """How rescore runs its jobs: rescore_execution if fit.yaml has one, else execution. Never a merge of both."""
        return self.rescore_execution if self.rescore_execution is not None else self.execution

    def warnings(self) -> list[str]:
        """Settings that are allowed but probably wrong: a job on a compute node cannot see the login node's /tmp."""
        if "slurm" not in (self.execution.backend, self.rescore_with().backend):
            return []
        return [
            f"{label} {path} is under /tmp, which is node-local; SLURM jobs will not see it. Use a shared filesystem"
            for label, path in (("trial_root", self.paths.trial_root), ("workdir", self.paths.workdir))
            if path.is_relative_to("/tmp")
        ]

    def trial_seed(self, trial_number: int) -> int:
        """A new Trial's RNG seed. fixed: the spec seed. per_trial: a hash of the spec seed and trial number,
        a positive int32, so a Study is reproducible from fit.yaml. A Retry keeps its original's seed instead.
        """
        if self.seed_policy == "fixed":
            return self.seed
        digest = hashlib.sha256(f"{self.seed}:{trial_number}".encode()).digest()
        return int.from_bytes(digest[:8], "big") % (2**31 - 1) + 1

    def initial_values(self) -> dict[str, float]:
        return {name: parameter.initial for name, parameter in self.parameters.items()}

    def spec_hash(self) -> str:
        """Identifies the fitting problem, so resume is refused if it changes.

        Covers Fit parameter names, bounds, scale and type; template dir contents; render_glob;
        run command; run_vars; seed and seed_policy. Not initial values, budgets, evaluator, cleanup or model
        version: cleanup changes what a Trial keeps, not its loss (ADR-0003).
        """
        return self._problem_hash(with_bounds=True)

    def spec_hash_without_bounds(self) -> str:
        """As spec_hash, without parameter bounds: equal for two specs whose Trials compute the same loss
        for the same params, so one's Trials can seed a Study of the other (fit --new-study --seed-from).
        """
        return self._problem_hash(with_bounds=False)

    def contains(self, params: dict[str, Any]) -> bool:
        """Whether params name exactly this spec's Fit parameters, each within its bounds."""
        return set(params) == set(self.parameters) and all(
            parameter.lower <= params[name] <= parameter.upper for name, parameter in self.parameters.items()
        )

    def _problem_hash(self, with_bounds: bool) -> str:
        problem = {
            "params": {
                name: ([parameter.lower, parameter.upper] if with_bounds else []) + [parameter.scale, parameter.type]
                for name, parameter in sorted(self.parameters.items())
            },
            "render_glob": list(self.render_glob),
            "run": self.run,
            "run_vars": self.run_vars,
            "seed": self.seed,
            "seed_policy": self.seed_policy,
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
    seed_policy = raw.get("seed_policy", "fixed")
    if seed_policy not in SEED_POLICIES:
        problems.append(f"seed_policy must be one of {', '.join(SEED_POLICIES)}, got {seed_policy!r}")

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

    for key in ("run", "evaluate", "cleanup"):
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
    rescore_execution = None
    if raw.get("rescore_execution") is not None:
        rescore_execution, rescore_problems = check_execution(raw["rescore_execution"], "rescore_execution")
        execution_problems += rescore_problems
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
        seed_policy=seed_policy,
        parameters=parameters,
        run_vars=dict(run_vars),
        run=raw["run"],
        evaluate=raw["evaluate"],
        allow_template_dir_refs=allow_template_dir_refs,
        execution=execution,
        rescore_execution=rescore_execution,
        minimiser=minimiser,
        max_retries=max_retries,
        circuit_breaker=circuit_breaker,
        model_version_command=model_version_command,
        cleanup=raw.get("cleanup"),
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


BACKENDS = ("local", "slurm")
SLURM_STRINGS = ("partition", "qos", "account")
SLURM_COUNTS = ("nodes", "ntasks", "cpus_per_task")
SLURM_FIELDS = ("time", *SLURM_STRINGS, *SLURM_COUNTS, "mem", "extra_args")
# sbatch -t: minutes, minutes:seconds, hours:minutes:seconds, days-hours, days-hours:minutes, days-hours:minutes:seconds.
SLURM_TIME = re.compile(r"(\d+-\d+(:\d+){0,2}|\d+(:\d+){0,2}|UNLIMITED|INFINITE)")


def check_execution(block: Any, label: str = "execution") -> tuple[Execution, list[str]]:
    """An execution block (or rescore_execution, which has the same schema); problems are named by label."""
    if not isinstance(block, dict):
        return Execution(), [f"{label} must be a mapping"]
    known = {"backend", "max_concurrent", "poll_interval", "slurm"} | ({"smoke_run_alone"} if label == "execution" else set())
    problems = [f"{label}: unknown field '{key}'" for key in sorted(set(block) - known)]
    backend = block.get("backend", "local")
    max_concurrent = block.get("max_concurrent", 1)
    poll_interval = block.get("poll_interval", 30.0)
    smoke_run_alone = block.get("smoke_run_alone", True)
    if backend not in BACKENDS:
        problems.append(f"{label}.backend must be one of {list(BACKENDS)}, got {backend!r}")
    if not (is_integer(max_concurrent) and max_concurrent >= 1):
        problems.append(f"{label}.max_concurrent must be a positive integer, got {max_concurrent!r}")
    if not (is_number(poll_interval) and poll_interval > 0):
        problems.append(f"{label}.poll_interval must be a positive number of seconds, got {poll_interval!r}")
    if not isinstance(smoke_run_alone, bool):
        problems.append(f"{label}.smoke_run_alone must be true or false, got {smoke_run_alone!r}")
    slurm = None
    if backend == "slurm":
        slurm, slurm_problems = check_slurm(block.get("slurm") or {}, label)
        problems += slurm_problems
    elif "slurm" in block:
        problems.append(f"{label}.slurm is only allowed when {label}.backend is slurm")
    return Execution(backend, max_concurrent, poll_interval, slurm, smoke_run_alone), problems


def check_slurm(block: Any, label: str = "execution") -> tuple[SlurmSettings | None, list[str]]:
    if not isinstance(block, dict):
        return None, [f"{label}.slurm must be a mapping"]
    problems = [f"{label}.slurm: unknown field '{key}'" for key in sorted(set(block) - set(SLURM_FIELDS))]
    time = block.get("time")
    if time is None:
        problems.append(f"{label}.slurm.time is required when {label}.backend is slurm")
    elif not isinstance(time, str):
        problems.append(
            f"{label}.slurm.time must be a quoted string such as '04:00:00' "
            f"(YAML reads an unquoted 04:00:00 as a number), got {time!r}"
        )
    elif not SLURM_TIME.fullmatch(time):
        problems.append(f"{label}.slurm.time must be a SLURM time such as '04:00:00' or '2-00:00:00', got {time!r}")
    for key in SLURM_STRINGS:
        if key in block and not (isinstance(block[key], str) and block[key]):
            problems.append(f"{label}.slurm.{key} must be a non-empty string, got {block[key]!r}")
    for key in SLURM_COUNTS:
        if key in block and not (is_integer(block[key]) and block[key] >= 1):
            problems.append(f"{label}.slurm.{key} must be a positive integer, got {block[key]!r}")
    mem = block.get("mem")
    if "mem" in block and not ((isinstance(mem, str) and mem) or (is_integer(mem) and mem >= 1)):
        problems.append(f"{label}.slurm.mem must be a size string such as '16G' or a whole number of MB, got {mem!r}")
    extra_args = block.get("extra_args", [])
    if not (isinstance(extra_args, list) and all(isinstance(arg, str) for arg in extra_args)):
        problems.append(f"{label}.slurm.extra_args must be a list of strings, got {extra_args!r}")
    if problems:
        return None, problems
    fields = {key: block[key] for key in SLURM_FIELDS if key in block}
    return SlurmSettings(**{**fields, "extra_args": tuple(extra_args)}), []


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


SHELL_EXPANSION = re.compile(r"\$\{([^{}]*)\}")


def protect_shell_expansions(command: str) -> str:
    """The command with each shell ${...} expansion (e.g. ${SLURM_NTASKS:-4}) brace-escaped, so str.format
    leaves it for the job's shell instead of reading it as a {name} placeholder."""
    return SHELL_EXPANSION.sub(r"${{\1}}", command)


def command_placeholders(command: str) -> set[str]:
    """Names used as {name} placeholders in a command; raises ValueError if malformed."""
    fields = [
        field for _, field, _, _ in string.Formatter().parse(protect_shell_expansions(command)) if field is not None
    ]
    return {field.split(".")[0].split("[")[0] for field in fields}
