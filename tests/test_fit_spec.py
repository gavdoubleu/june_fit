"""FitSpec load checks: each bad fit.yaml is rejected with a clear message.

Seeded from the prototype's accept/reject cases (prototypes/fit_yaml_render).
"""

import pytest

from june_fit import fit_spec
from june_fit.cli import main


def set_param(name, **fields):
    def change(fit):
        fit["params"].setdefault(name, {"bounds": [0.0, 1.0], "initial": 0.5}).update(fields)
    return change


def add_to_command(key, text):
    def change(fit):
        fit[key] += text
    return change


def remove(key):
    def change(fit):
        del fit[key]
    return change


REJECTED = {
    "max_retries negative": (lambda fit: fit.update(max_retries=-1), "max_retries must be a non-negative integer"),
    "circuit_breaker zero": (lambda fit: fit.update(circuit_breaker=0), "circuit_breaker must be a positive integer"),
    "unknown backend": (lambda fit: fit.update(execution={"backend": "pbs"}), "execution.backend must be one of"),
    "max_concurrent zero": (lambda fit: fit.update(execution={"max_concurrent": 0}), "max_concurrent must be a positive"),
    "poll_interval negative": (lambda fit: fit.update(execution={"poll_interval": -1}), "poll_interval must be a positive"),
    "smoke_run_alone not bool": (lambda fit: fit.update(execution={"smoke_run_alone": "no"}), "smoke_run_alone must be true or false"),
    "smoke_run_alone in rescore_execution": (
        lambda fit: fit.update(rescore_execution={"smoke_run_alone": False}),
        "rescore_execution: unknown field 'smoke_run_alone'",
    ),
    "n_trials not integer": (lambda fit: fit.update(minimiser={"n_trials": 2.5}), "n_trials must be a positive integer"),
    "sampler_kwargs not mapping": (lambda fit: fit.update(minimiser={"sampler_kwargs": [1]}), "sampler_kwargs must be a mapping"),
    "unknown minimiser field": (lambda fit: fit.update(minimiser={"samplr": "TPESampler"}), "minimiser: unknown field 'samplr'"),
    "name not identifier": (set_param("bad-name"), "'bad-name': not a valid identifier"),
    "bounds not increasing": (set_param("seed_multiplier", bounds=[5.0, 5.0]), "lower bound must be below upper"),
    "log scale lower bound zero": (set_param("seed_multiplier", bounds=[0, 10.0]), "log scale needs lower bound > 0"),
    "unknown scale": (set_param("seed_multiplier", scale="cubic"), "scale must be linear or log"),
    "initial out of bounds": (set_param("infectiousness_scale", initial=99.0), "initial 99.0 outside [20.0, 60.0]"),
    "int bounds not integer": (set_param("ignition_offset", bounds=[-10.5, 10]), "int parameter needs integer bounds"),
    "int initial not integer": (set_param("ignition_offset", initial=0.5), "int parameter needs integer initial"),
    "unknown type": (set_param("ignition_offset", type="complex"), "type must be float or int"),
    "param clashes with built-in": (set_param("seed"), "'seed': clashes with built-in"),
    "run_var clashes with built-in": (lambda fit: fit["run_vars"].update(trial_dir="x"), "'trial_dir': clashes with built-in"),
    "run_var clashes with param": (lambda fit: fit["run_vars"].update(seed_multiplier=1), "'seed_multiplier': declared as both"),
    "unknown run placeholder": (add_to_command("run", " --nodes {nodes}"), "run: unknown placeholder(s) ['nodes']"),
    "unknown evaluate placeholder": (add_to_command("evaluate", " {beta}"), "evaluate: unknown placeholder(s) ['beta']"),
    "unbalanced quote in evaluate": (add_to_command("evaluate", " 'oops"), "evaluate: cannot split into words: No closing quotation"),
    "evaluate ignores result_path": (
        lambda fit: fit.update(evaluate="python evaluate.py --out {trial_dir}/result.json"),
        "evaluate: must write its result to {result_path}",
    ),
    "fit param in command": (add_to_command("run", " {seed_multiplier}"), "run: unknown placeholder(s) ['seed_multiplier']"),
    "missing name": (remove("name"), "missing required key 'name'"),
    "missing render_glob": (remove("render_glob"), "missing required key 'render_glob'"),
    "missing templates": (remove("templates"), "missing required key 'templates'"),
    "zero seed": (lambda fit: fit.update(seed=0), "seed must be a non-zero integer"),
    "unknown seed_policy": (lambda fit: fit.update(seed_policy="random"), "seed_policy must be one of fixed, per_trial"),
    "unknown top-level key": (lambda fit: fit.update(paramz={}), "unknown key 'paramz'"),
    "template dir missing": (lambda fit: fit.update(templates="nowhere"), "template dir does not exist"),
    "render_glob matches nothing": (lambda fit: fit["render_glob"].append("*.json"), "render_glob '*.json' matches no file"),
}


@pytest.mark.parametrize("case", REJECTED, ids=list(REJECTED))
def test_validate_rejects_bad_fit(fit_dir, capsys, case):
    change, expected_message = REJECTED[case]
    fit_dir.edit_fit(change)
    assert main(["validate", str(fit_dir.fit_path)]) != 0
    assert expected_message in capsys.readouterr().err


def test_all_problems_reported_at_once(fit_dir):
    fit_dir.edit_fit(set_param("seed", bounds=[1.0, 0.0]))
    with pytest.raises(fit_spec.FitSpecError) as caught:
        fit_spec.load(fit_dir.fit_path)
    assert len(caught.value.problems) >= 2


def test_validate_rejects_missing_workdir(fit_dir, capsys):
    fit_dir.edit_fit(lambda fit: fit.update(workdir="no_such_dir"))
    assert main(["validate", str(fit_dir.fit_path)]) != 0
    assert "workdir does not exist" in capsys.readouterr().err


def test_paths_resolved_absolute_against_fit_dir(fit_dir, monkeypatch, tmp_path):
    (fit_dir.root / "run_here").mkdir()
    fit_dir.edit_fit(lambda fit: fit.update(workdir="run_here"))
    monkeypatch.chdir(tmp_path)
    spec = fit_spec.load("fit/fit.yaml")
    assert spec.paths.workdir == fit_dir.root / "run_here"
    assert spec.paths.trial_root == fit_dir.root / "trials"
    assert spec.paths.template_dir == fit_dir.template_dir


def test_defaults(fit_dir):
    spec = fit_spec.load(fit_dir.fit_path)
    assert spec.paths.workdir == fit_dir.root
    assert spec.parameters["infectiousness_scale"].scale == "linear"
    assert spec.parameters["ignition_offset"].type == "int"
    assert spec.initial_values() == {"infectiousness_scale": 39.8, "seed_multiplier": 1.0, "ignition_offset": 0}
    assert spec.max_retries == 2 and spec.circuit_breaker == 3
    assert spec.seed_policy == "fixed"


def test_failure_settings_are_read(fit_dir):
    fit_dir.edit_fit(lambda fit: fit.update(max_retries=0, circuit_breaker=5))
    spec = fit_spec.load(fit_dir.fit_path)
    assert spec.max_retries == 0 and spec.circuit_breaker == 5


def test_fixed_seed_policy_gives_every_trial_the_spec_seed(fit_dir):
    spec = fit_spec.load(fit_dir.fit_path)
    assert {spec.trial_seed(trial_number) for trial_number in range(1, 50)} == {spec.seed}


def test_per_trial_seeds_are_reproducible_distinct_and_positive_int32(fit_dir):
    fit_dir.edit_fit(lambda fit: fit.update(seed_policy="per_trial"))
    spec = fit_spec.load(fit_dir.fit_path)
    seeds = [spec.trial_seed(trial_number) for trial_number in range(1, 200)]
    assert seeds == [fit_spec.load(fit_dir.fit_path).trial_seed(trial_number) for trial_number in range(1, 200)]
    assert len(set(seeds)) == len(seeds)
    assert all(0 < seed < 2**31 for seed in seeds)


def test_per_trial_seeds_depend_on_the_spec_seed(fit_dir):
    fit_dir.edit_fit(lambda fit: fit.update(seed_policy="per_trial"))
    first = fit_spec.load(fit_dir.fit_path).trial_seed(1)
    fit_dir.edit_fit(lambda fit: fit.update(seed=fit["seed"] + 1))
    assert fit_spec.load(fit_dir.fit_path).trial_seed(1) != first


def test_seed_policy_is_part_of_the_spec_hash(fit_dir):
    fixed_hash = fit_spec.load(fit_dir.fit_path).spec_hash()
    fit_dir.edit_fit(lambda fit: fit.update(seed_policy="per_trial"))
    assert fit_spec.load(fit_dir.fit_path).spec_hash() != fixed_hash
