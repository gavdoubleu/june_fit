"""Renderer behaviour, through `june-fit render --out` and render()."""

import re
from pathlib import Path

import pytest
import yaml

from conftest import BINARY_TEMPLATE
from june_fit import fit_spec, renderer
from june_fit.cli import main


def render_out(fit_dir, out_dir) -> int:
    return main(["render", str(fit_dir.fit_path), "--out", str(out_dir)])


def tree(directory: Path) -> set[str]:
    return {str(path.relative_to(directory)) for path in directory.rglob("*") if path.is_file()}


def test_render_out_writes_initial_values(fit_dir, tmp_path):
    out_dir = tmp_path / "out"
    assert render_out(fit_dir, out_dir) == 0
    disease = yaml.safe_load((out_dir / "disease/disease.yaml").read_text())
    assert disease == {"max_infectiousness": 39.8, "asymptomatic_scale": 31.84, "offset": 0}
    assert (out_dir / "infection_seeds.csv").read_text() == "date,cases\n2020-02-28,12.0\n"


def test_render_out_resolves_builtins_as_config_dir(fit_dir, tmp_path):
    out_dir = tmp_path / "out"
    render_out(fit_dir, out_dir)
    simulation = yaml.safe_load((out_dir / "simulation.yaml").read_text())
    assert simulation["config_paths"]["disease_file"] == f"{out_dir}/disease/disease.yaml"
    assert simulation["world"] == "/nobackup/worlds/england.h5"


def test_rendered_dir_mirrors_template_layout(fit_dir, tmp_path):
    out_dir = tmp_path / "out"
    render_out(fit_dir, out_dir)
    assert tree(out_dir) == tree(fit_dir.template_dir)


def test_files_outside_render_glob_copied_byte_for_byte(fit_dir, tmp_path):
    out_dir = tmp_path / "out"
    render_out(fit_dir, out_dir)
    assert (out_dir / "notes.txt").read_bytes() == (fit_dir.template_dir / "notes.txt").read_bytes()
    assert (out_dir / BINARY_TEMPLATE[0]).read_bytes() == BINARY_TEMPLATE[1]


def test_render_glob_is_relative_to_template_root(fit_dir, tmp_path):
    fit_dir.edit_fit(lambda fit: fit.update(render_glob=["*.yaml", "*.csv"]))
    fit_dir.write_template("disease/disease.yaml", "untouched: {{ not_rendered }}\n")
    fit_dir.write_template("extra.yaml", "a: {{ infectiousness_scale }}\nb: {{ ignition_offset }}\n")
    out_dir = tmp_path / "out"
    assert render_out(fit_dir, out_dir) == 0
    assert (out_dir / "disease/disease.yaml").read_text() == "untouched: {{ not_rendered }}\n"


def test_render_with_given_values(fit_dir, tmp_path):
    spec = fit_spec.load(fit_dir.fit_path)
    values = {"infectiousness_scale": 25.0, "seed_multiplier": 3.3, "ignition_offset": -2}
    config_dir = tmp_path / "trial-0007" / "config"
    builtins = {"trial_dir": str(config_dir.parent), "config_dir": str(config_dir), "seed": 42, "trial_id": "0007"}
    report = renderer.render(spec, values, builtins, config_dir)
    assert report.config_dir == config_dir
    assert yaml.safe_load((config_dir / "disease/disease.yaml").read_text())["max_infectiousness"] == 25.0


def test_value_dependent_expression_error_is_render_error(fit_dir, tmp_path):
    fit_dir.write_template(
        "disease/disease.yaml",
        "max_infectiousness: {{ infectiousness_scale }}\noffset: {{ 1 / ignition_offset }}\n",
    )
    spec = fit_spec.load(fit_dir.fit_path)
    values = {"infectiousness_scale": 25.0, "seed_multiplier": 3.3, "ignition_offset": 0}
    config_dir = tmp_path / "out"
    builtins = {"trial_dir": str(tmp_path), "config_dir": str(config_dir), "seed": 42, "trial_id": "0001"}
    with pytest.raises(renderer.RenderError, match=r"disease/disease.yaml: ZeroDivisionError"):
        renderer.render(spec, values, builtins, config_dir)
    assert not config_dir.exists()


def test_undeclared_placeholder_fails_render(fit_dir, tmp_path, capsys):
    fit_dir.write_template("disease/disease.yaml", "recovery: {{ recovery_rate }}\n")
    out_dir = tmp_path / "out"
    assert render_out(fit_dir, out_dir) != 0
    error = capsys.readouterr().err
    assert "recovery_rate" in error and "disease/disease.yaml" in error


def test_undeclared_placeholder_fails_validate(fit_dir, capsys):
    fit_dir.write_template("simulation.yaml", "x: {{ trial_idd }}\n")
    assert main(["validate", str(fit_dir.fit_path)]) != 0
    assert "trial_idd" in capsys.readouterr().err


def test_template_syntax_error_reports_file_and_line(fit_dir, tmp_path, capsys):
    fit_dir.write_template("simulation.yaml", "a: 1\nb: {{ infectiousness_scale \n")
    assert render_out(fit_dir, tmp_path / "out") != 0
    assert "simulation.yaml:2" in capsys.readouterr().err


@pytest.mark.parametrize("break_template", ["undefined", "syntax"])
def test_failed_render_leaves_no_partial_output(fit_dir, tmp_path, break_template):
    # zz_ sorts last, so earlier files have been rendered before the failure.
    text = "{{ missing }}\n" if break_template == "undefined" else "{{ \n"
    fit_dir.write_template("zz_last.yaml", text)
    out_dir = tmp_path / "out"
    assert render_out(fit_dir, out_dir) != 0
    assert list(tmp_path.iterdir()) == [fit_dir.root]


def test_validate_leaves_only_empty_trial_root(fit_dir):
    assert main(["validate", str(fit_dir.fit_path)]) == 0
    assert list((fit_dir.root / "trials").iterdir()) == []


def test_render_refuses_non_empty_out_dir(fit_dir, tmp_path, capsys):
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    (out_dir / "keep.txt").write_text("mine")
    assert render_out(fit_dir, out_dir) != 0
    assert "not empty" in capsys.readouterr().err
    assert (out_dir / "keep.txt").read_text() == "mine"


def test_render_into_existing_empty_out_dir(fit_dir, tmp_path):
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    assert render_out(fit_dir, out_dir) == 0
    assert (out_dir / "simulation.yaml").is_file()


def trial_builtins(config_dir):
    return {"trial_dir": str(config_dir.parent), "config_dir": str(config_dir), "seed": 42, "trial_id": "1"}


@pytest.mark.parametrize(
    "values, message",
    [
        ({"infectiousness_scale": 99.0, "seed_multiplier": 1.0, "ignition_offset": 0}, "outside [20.0, 60.0]"),
        ({"infectiousness_scale": 30.0, "seed_multiplier": 1.0}, "missing value(s) ['ignition_offset']"),
        ({"infectiousness_scale": 30.0, "seed_multiplier": 1.0, "ignition_offset": 0, "beta": 1}, "unknown value(s) ['beta']"),
        ({"infectiousness_scale": 30.0, "seed_multiplier": 1.0, "ignition_offset": 1.5}, "must be an integer"),
    ],
    ids=["out of bounds", "missing", "unknown", "int not integer"],
)
def test_render_rejects_bad_values(fit_dir, tmp_path, values, message):
    spec = fit_spec.load(fit_dir.fit_path)
    config_dir = tmp_path / "trial" / "config"
    with pytest.raises(renderer.RenderError, match=re.escape(message)):
        renderer.render(spec, values, trial_builtins(config_dir), config_dir)
    assert not config_dir.exists()


def template_state(fit_dir) -> tuple[set[str], str]:
    return tree(fit_dir.template_dir), fit_spec.load(fit_dir.fit_path).spec_hash()


@pytest.mark.parametrize("relative_out", ["new", "disease", "."], ids=["new subdir", "template subdir", "template dir"])
def test_render_refuses_out_dir_inside_template_dir(fit_dir, relative_out):
    # With template dir refs allowed, the leak guard does not catch a config_dir inside the template dir.
    fit_dir.edit_fit(lambda fit: fit.update(allow_template_dir_refs=True))
    spec = fit_spec.load(fit_dir.fit_path)
    before = template_state(fit_dir)
    out_dir = fit_dir.template_dir / relative_out
    with pytest.raises(renderer.RenderError, match="inside the template dir"):
        renderer.render(spec, spec.initial_values(), trial_builtins(out_dir), out_dir)
    assert template_state(fit_dir) == before
    assert not (fit_dir.template_dir / "new").exists()


@pytest.mark.parametrize("relative_out", ["trials", "trials/trial-0007", "trials/trial-0007/config"])
def test_render_out_refuses_dir_inside_trial_root(fit_dir, relative_out, capsys):
    out_dir = fit_dir.root / relative_out
    assert render_out(fit_dir, out_dir) == 1
    assert "inside trial_root" in capsys.readouterr().err
    assert not (fit_dir.root / "trials" / "trial-0007").exists()


def test_fit_owned_render_may_use_trial_root(fit_dir):
    spec = fit_spec.load(fit_dir.fit_path)
    config_dir = spec.paths.trial_root / "trial-0001" / "config"
    renderer.render(spec, spec.initial_values(), trial_builtins(config_dir), config_dir, fit_owned=True)
    assert (config_dir / "simulation.yaml").is_file()
