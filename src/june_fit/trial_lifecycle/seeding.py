"""Seeding: which earlier Trials may seed a new Study, and the proof that their losses carry over.

The sampler never discards a seed, so a wrong one is a wrong loss for good. A Trial of an earlier spec is
seeded only if the new spec, at the Trial's values, describes the same model run. Two specs that differ only
in bounds have identical templates, so their hashes prove it. With added Fit parameters (--seed-at) the
templates differ, so it is proved Trial by Trial: the new spec is rendered as that Trial (its paths, seed and
values, plus the --seed-at values) and compared with the configs the Trial ran. One difference refuses the
whole request.

Reads only: the earlier Fit's Trial database, Study and Trial dirs are never written to.
"""

from __future__ import annotations

import re
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

from june_fit import fit_status, renderer
from june_fit.evaluator import fill_run_vars
from june_fit.fit_spec import FitSpec, is_integer
from june_fit.trial_dir import TrialDir
from june_fit.trial_store import FINAL_STATES, ScoreRecord, TrialRecord, TrialStoreError


class SeedSpecMismatch(TrialStoreError):
    """--seed-from named a spec whose Trials' losses do not, or cannot be shown to, carry over to the current one."""


class NothingToSeed(TrialStoreError):
    """--seed-from named another Fit, but none of its Trials can be seeded."""


@dataclass(frozen=True)
class Seed:
    """An earlier Trial as the new Study sees it: params are its own plus any added ones."""

    trial: TrialRecord
    params: dict[str, Any]
    loss: float


@dataclass(frozen=True)
class Harvest:
    """The seeds found in one Trial database, and how many of its other Trials were left out, by reason."""

    seeds: list[Seed]
    other_spec: int
    outside: int
    unscored: int
    running: int

    def left_out(self) -> str:
        reasons = (
            (self.other_spec, "with another spec hash"),
            (self.outside, "outside the current bounds"),
        )
        return "".join(f"; not seeded: {count} {reason}" for count, reason in reasons if count)


def harvest(
    spec: FitSpec,
    trials: Iterable[TrialRecord],
    scores: Iterable[ScoreRecord],
    evaluator_id: str,
    added_by_hash: dict[str, dict[str, Any]],
) -> Harvest:
    """Complete Trials within spec's bounds and scored by evaluator_id.

    added_by_hash: the spec hashes accepted, each with the values of the Fit parameters its Trials lack.
    """
    trials = list(trials)
    losses = {score.trial_id: score.loss for score in scores if score.evaluator_id == evaluator_id}
    seeds, other_spec, outside, unscored = [], 0, 0, 0
    for trial in trials:
        if trial.state != "complete":
            continue
        if trial.spec_hash not in added_by_hash:
            other_spec += 1
            continue
        params = {**trial.params, **added_by_hash[trial.spec_hash]}
        if not spec.contains(params):
            outside += 1
        elif trial.id not in losses:
            unscored += 1
        else:
            seeds.append(Seed(trial, params, losses[trial.id]))
    running = sum(1 for trial in trials if trial.state not in FINAL_STATES)
    return Harvest(seeds, other_spec, outside, unscored, running)


def harvest_other_fit(spec: FitSpec, seed_from: FitSpec, evaluator_id: str, added: dict[str, Any]) -> Harvest:
    """As harvest, from seed_from's own Trial database, or its status snapshot while a fitter holds that."""
    try:
        view = fit_status.load_view(seed_from)
    except fit_status.FitStatusError as error:
        raise NothingToSeed(f"--seed-from {seed_from.path}: {error}") from error
    return harvest(spec, view.trials, view.scores, evaluator_id, {seed_from.spec_hash(): added})


def check_request(spec: FitSpec, seed_from: FitSpec, seed_at: dict[str, float]) -> dict[str, Any]:
    """Refuse a seed_from that cannot describe spec's model runs; return seed_at, typed as spec's parameters.

    What can only be judged Trial by Trial (the templates) is left to check_same_runs.
    """
    prefix = f"--seed-from {seed_from.path}"
    if seed_from.paths.workdir != spec.paths.workdir:
        raise SeedSpecMismatch(
            f"{prefix} has another workdir ({seed_from.paths.workdir}, not {spec.paths.workdir}), so relative paths "
            "in its run and evaluate commands name other files"
        )
    added = set(spec.parameters) - set(seed_from.parameters)
    if not seed_at:
        if seed_from.spec_hash_without_bounds() == spec.spec_hash_without_bounds():
            return {}
        hint = f". To seed across added Fit parameter(s) {sorted(added)}, state their value in those Trials with --seed-at"
        raise SeedSpecMismatch(
            f"{prefix} differs from {spec.path} in more than parameter bounds "
            "(parameter names, scale or type, templates, render_glob, run, run_vars, seed or seed_policy), "
            "so its Trials' losses do not carry over" + (hint if added else "")
        )

    if set(seed_at) != added:
        raise SeedSpecMismatch(
            f"--seed-at must name exactly the Fit parameters that {spec.path} adds to {seed_from.path}: "
            f"{sorted(added) or 'none'}, got {sorted(seed_at)}"
        )
    problems = []
    if removed := set(seed_from.parameters) - set(spec.parameters):
        problems.append(f"Fit parameter(s) {sorted(removed)} were removed")
    for name in sorted(set(spec.parameters) & set(seed_from.parameters)):
        new, old = spec.parameters[name], seed_from.parameters[name]
        if (new.scale, new.type) != (old.scale, old.type):
            problems.append(f"Fit parameter '{name}' changed scale or type")
    if (seed_from.seed, seed_from.seed_policy) != (spec.seed, spec.seed_policy):
        problems.append("seed or seed_policy differs")
    if fill_run_vars(seed_from.run, seed_from.run_vars) != fill_run_vars(spec.run, spec.run_vars):
        problems.append("the run command differs once its run_vars are filled in")
    if problems:
        raise SeedSpecMismatch(f"{prefix}: its Trials' losses do not carry over: " + "; ".join(problems))
    return {name: typed_value(spec, name, value) for name, value in seed_at.items()}


def typed_value(spec: FitSpec, name: str, value: float) -> float:
    """value as the sampler would give it (so 1 renders as 1.0 for a float parameter), checked against the bounds."""
    parameter = spec.parameters[name]
    if parameter.type == "int" and not is_integer(value):
        raise SeedSpecMismatch(f"--seed-at {name}={value}: an int Fit parameter needs an integer")
    if not parameter.lower <= value <= parameter.upper:
        raise SeedSpecMismatch(
            f"--seed-at {name}={value} is outside its bounds [{parameter.lower}, {parameter.upper}], "
            "so no Trial could be seeded"
        )
    return value if parameter.type == "int" else float(value)


def check_same_runs(spec: FitSpec, seed_from: FitSpec, seeds: Iterable[Seed]) -> None:
    """Refuse unless spec, rendered as each seed's Trial, gives the configs that Trial ran."""
    for seed in seeds:
        trial = seed.trial
        trial_dir = TrialDir.of(seed_from, trial.trial_number)
        prefix = f"--seed-from {seed_from.path}: Trial {trial.trial_number}"
        if not trial_dir.config_dir.is_dir() or renderer.config_hash(trial_dir.config_dir) != trial.config_hash:
            raise SeedSpecMismatch(
                f"{prefix}: its configs in {trial_dir.config_dir} are missing or have changed since it ran, "
                "so they cannot be compared"
            )
        with tempfile.TemporaryDirectory(prefix="june-fit-seed-") as scratch:
            target = renderer.RenderTarget.as_trial(trial_dir, trial.seed, Path(scratch) / "config")
            try:
                renderer.render(spec, seed.params, target)
            except renderer.RenderError as error:
                raise SeedSpecMismatch(f"{prefix}: {spec.path} does not render at its values: {error}") from error
            difference = config_difference(trial_dir.config_dir, target.out_dir)
        if difference is not None:
            raise SeedSpecMismatch(
                f"{prefix}: {spec.path} at {fit_status.format_params(seed.params)} is not the model run it was: "
                f"{difference}. Nothing was seeded"
            )


# Comparing configs: YAML by content, so comments, layout and 1 against 1.0 don't count; anything else by bytes.


def config_difference(ran: Path, new: Path) -> str | None:
    """The first difference between two config dirs that a model could see, or None."""
    ran_files, new_files = relative_files(ran), relative_files(new)
    if ran_files != new_files:
        return f"file(s) {sorted(str(path) for path in ran_files ^ new_files)} are in only one of the two"
    for path in sorted(ran_files):
        ran_bytes, new_bytes = (ran / path).read_bytes(), (new / path).read_bytes()
        if ran_bytes == new_bytes:
            continue
        if path.suffix not in renderer.YAML_SUFFIXES:
            return f"{path} differs"
        try:
            ran_documents, new_documents = list(yaml.compose_all(ran_bytes)), list(yaml.compose_all(new_bytes))
        except yaml.YAMLError:
            return f"{path} differs, and is not YAML that can be compared by content"
        if len(ran_documents) != len(new_documents):
            return f"{path} holds another number of YAML documents"
        for ran_document, new_document in zip(ran_documents, new_documents):
            if difference := node_difference(ran_document, new_document, ""):
                return f"{path}: {difference}"
    return None


def relative_files(root: Path) -> set[Path]:
    return {path.relative_to(root) for path in root.rglob("*") if path.is_file()}


def node_difference(ran: yaml.Node | None, new: yaml.Node | None, where: str) -> str | None:
    """The first difference between two YAML trees, or None.

    Trees, not loaded values: a model may read key order, duplicate keys and true against 1, which loading hides.
    """
    place = where or "top level"
    if ran is None or new is None:
        return None if ran is new else f"{place}: one of the two is empty"
    if isinstance(ran, yaml.ScalarNode) and isinstance(new, yaml.ScalarNode):
        return None if same_scalar(ran, new) else f"{place}: {new.value!r}, but it ran with {ran.value!r}"
    if type(ran) is not type(new) or ran.tag != new.tag:
        return f"{place}: another kind of value"
    if len(ran.value) != len(new.value):
        return f"{place}: {len(new.value)} entries, but it ran with {len(ran.value)}"
    if isinstance(ran, yaml.SequenceNode):
        pairs = ((f"{where}[{index}]", *items) for index, items in enumerate(zip(ran.value, new.value)))
    else:
        pairs = []
        for (ran_key, ran_value), (new_key, new_value) in zip(ran.value, new.value):
            if difference := node_difference(ran_key, new_key, f"{place}, a key"):
                return difference
            key = ran_key.value if isinstance(ran_key, yaml.ScalarNode) else "?"
            pairs.append((f"{where}.{key}" if where else key, ran_value, new_value))
    return next(filter(None, (node_difference(*items, inner) for inner, *items in pairs)), None)


NUMBER_TAGS = {"tag:yaml.org,2002:int", "tag:yaml.org,2002:float"}
# No octal, hex, sexagesimal or underscores: YAML parsers read those differently, so they must match as text.
PLAIN_NUMBER = re.compile(r"[-+]?(0|[1-9][0-9]*)(\.[0-9]*)?([eE][-+]?[0-9]+)?")


def same_scalar(ran: yaml.ScalarNode, new: yaml.ScalarNode) -> bool:
    """Same type and text, or two plain decimal numbers of exactly the same value."""
    if ran.tag == new.tag and ran.value == new.value:
        return True
    return (
        {ran.tag, new.tag} <= NUMBER_TAGS
        and all(PLAIN_NUMBER.fullmatch(node.value) for node in (ran, new))
        and Decimal(ran.value) == Decimal(new.value)
    )
