"""FitPaths layout rules: fit.yaml may not nest the template dir, workdir and trial_root in ways
that would write into the templates or put user files in the dir the fit owns."""

import re
from pathlib import Path

import pytest

from june_fit import fit_spec

TRIAL_ROOT_IN_TEMPLATES = "trial_root .* is inside the template dir"
TEMPLATES_IN_TRIAL_ROOT = "template dir .* is inside trial_root"
WORKDIR_IN_TEMPLATES = "workdir .* is inside the template dir"
WORKDIR_IN_TRIAL_ROOT = "workdir .* is inside trial_root"
ALL_RULES = (TRIAL_ROOT_IN_TEMPLATES, TEMPLATES_IN_TRIAL_ROOT, WORKDIR_IN_TEMPLATES, WORKDIR_IN_TRIAL_ROOT)
SEIR_FIT = Path(__file__).parent.parent / "examples" / "seir" / "fit.yaml"


def load_problems(fit_dir, **fields) -> list[str]:
    fit_dir.edit_fit(lambda fit: fit.update(fields))
    with pytest.raises(fit_spec.FitSpecError) as caught:
        fit_spec.load(fit_dir.fit_path)
    return caught.value.problems


def matched_rules(problems: list[str]) -> set[str]:
    return {rule for rule in ALL_RULES for problem in problems if re.search(rule, problem)}


@pytest.mark.parametrize("trial_root", ["templates", "templates/trials"], ids=["equal", "inside"])
def test_refuses_trial_root_in_template_dir(fit_dir, trial_root):
    assert matched_rules(load_problems(fit_dir, trial_root=trial_root)) == {TRIAL_ROOT_IN_TEMPLATES}


def test_refuses_template_dir_in_trial_root(fit_dir):
    (fit_dir.root / "work").mkdir()
    fit_dir.template_dir.rename(fit_dir.root / "work" / "templates")
    problems = load_problems(fit_dir, trial_root="work", templates="work/templates")
    assert matched_rules(problems) == {TEMPLATES_IN_TRIAL_ROOT}


@pytest.mark.parametrize("workdir", ["templates", "templates/disease"], ids=["equal", "inside"])
def test_refuses_workdir_in_template_dir(fit_dir, workdir):
    assert matched_rules(load_problems(fit_dir, workdir=workdir)) == {WORKDIR_IN_TEMPLATES}


@pytest.mark.parametrize("workdir", ["trials", "trials/run"], ids=["equal", "inside"])
def test_refuses_workdir_in_trial_root(fit_dir, workdir):
    assert matched_rules(load_problems(fit_dir, workdir=workdir)) == {WORKDIR_IN_TRIAL_ROOT}


def test_templates_in_fit_dir_reports_every_broken_rule(fit_dir):
    problems = load_problems(fit_dir, templates=".", render_glob=["templates/**/*.yaml"])
    assert matched_rules(problems) == {TRIAL_ROOT_IN_TEMPLATES, WORKDIR_IN_TEMPLATES}


def test_missing_templates_reports_no_layout_problem(fit_dir):
    fit_dir.edit_fit(lambda fit: fit.pop("templates"))
    with pytest.raises(fit_spec.FitSpecError) as caught:
        fit_spec.load(fit_dir.fit_path)
    assert matched_rules(caught.value.problems) == set()
    assert any("templates" in problem for problem in caught.value.problems)


def test_default_layout_allowed(fit_dir):
    spec = fit_spec.load(fit_dir.fit_path)
    assert spec.paths.template_dir.parent == spec.paths.workdir == spec.paths.trial_root.parent


def test_sibling_dirs_outside_fit_dir_allowed(fit_dir):
    fit_dir.edit_fit(lambda fit: fit.update(trial_root="../elsewhere/trials", workdir="../elsewhere"))
    spec = fit_spec.load(fit_dir.fit_path)
    assert spec.paths.trial_root.is_relative_to(spec.paths.workdir)


def test_seir_example_allowed():
    fit_spec.load(SEIR_FIT)
