"""Renderer checks: unused declarations, YAML parse, leak guard, config hash, shift_days."""

import re
import shutil

import pytest

from conftest import BINARY_TEMPLATE
from june_fit import fit_spec, renderer
from june_fit.cli import main
from june_fit.renderer import RenderTarget


def validate(fit_dir) -> int:
    return main(["validate", str(fit_dir.fit_path)])


def test_unused_fit_parameter_fails_validate(fit_dir, capsys):
    fit_dir.write_template("disease/disease.yaml", "max_infectiousness: {{ infectiousness_scale }}\n")
    assert validate(fit_dir) != 0
    error = capsys.readouterr().err
    assert "ignition_offset" in error and "unused" in error


def test_unused_run_var_fails_validate(fit_dir, capsys):
    fit_dir.edit_fit(lambda fit: fit["run_vars"].update(spare="x"))
    assert validate(fit_dir) != 0
    error = capsys.readouterr().err
    assert "spare" in error and "unused" in error


def test_run_var_used_only_in_command_passes(fit_dir):
    fit_dir.write_template("simulation.yaml", "time:\n  start_date: 2020-02-28\n")
    assert validate(fit_dir) == 0


def test_builtins_never_count_as_unused(fit_dir):
    fit_dir.write_template("simulation.yaml", "plain: true\n")
    fit_dir.edit_fit(lambda fit: fit.update(run="model --world {world}", evaluate="python evaluate.py {result_path}"))
    assert validate(fit_dir) == 0


def test_broken_rendered_yaml_reports_file_and_line(fit_dir, capsys):
    fit_dir.write_template("disease/disease.yaml", "a: {{ infectiousness_scale }}\nb: {{ ignition_offset }}\n  c: [1\n")
    assert validate(fit_dir) != 0
    assert "disease/disease.yaml:3" in capsys.readouterr().err


def test_yaml_check_skips_non_yaml_files(fit_dir):
    fit_dir.write_template("infection_seeds.csv", "date: {{ seed_multiplier }}\n  bad: [\n")
    assert validate(fit_dir) == 0


SIMULATION_HEAD = "time:\n  start_date: 2020-02-28\nworld: {{ world }}\n"


def test_absolute_template_dir_reference_errors(fit_dir, capsys):
    fit_dir.write_template("simulation.yaml", SIMULATION_HEAD + f"disease_file: {fit_dir.template_dir}/disease/disease.yaml\n")
    assert validate(fit_dir) != 0
    error = capsys.readouterr().err
    assert "simulation.yaml:4" in error and "template dir" in error


@pytest.mark.parametrize(
    "line",
    ["disease_file: templates/disease/disease.yaml", "disease_file: ./templates/disease.yaml", 'source: "templates"'],
    ids=["bare", "dot slash", "quoted"],
)
def test_relative_template_dir_reference_errors(fit_dir, capsys, line):
    fit_dir.write_template("simulation.yaml", SIMULATION_HEAD + line + "\n")
    assert validate(fit_dir) != 0
    assert "simulation.yaml:4" in capsys.readouterr().err


@pytest.mark.parametrize(
    "line",
    ["templates_version: 2", "other: my_templates/x.yaml", "other: /data/templates/x.yaml"],
    ids=["key prefix", "suffix of name", "inside other path"],
)
def test_non_path_uses_of_template_dir_name_pass(fit_dir, line):
    fit_dir.write_template("simulation.yaml", SIMULATION_HEAD + line + "\n")
    assert validate(fit_dir) == 0


def test_allow_template_dir_refs_disables_leak_guard(fit_dir):
    fit_dir.write_template("simulation.yaml", SIMULATION_HEAD + f"a: {fit_dir.template_dir}/x\nb: templates/y\n")
    fit_dir.edit_fit(lambda fit: fit.update(allow_template_dir_refs=True))
    assert validate(fit_dir) == 0


def test_allow_template_dir_refs_must_be_boolean(fit_dir, capsys):
    fit_dir.edit_fit(lambda fit: fit.update(allow_template_dir_refs="yes please"))
    assert validate(fit_dir) != 0
    assert "allow_template_dir_refs" in capsys.readouterr().err


def render_hash(fit_dir, out_dir, values=None) -> str:
    """Config hash of a render by hand into out_dir, emptied first: same dir, so the same built-in paths."""
    shutil.rmtree(out_dir, ignore_errors=True)
    spec = fit_spec.load(fit_dir.fit_path)
    return renderer.render(spec, values or spec.initial_values(), RenderTarget.by_hand(spec, out_dir)).config_hash


def test_config_hash_stable_for_same_values(fit_dir, tmp_path):
    first = render_hash(fit_dir, tmp_path / "out")
    assert re.fullmatch(r"[0-9a-f]{64}", first)
    assert render_hash(fit_dir, tmp_path / "out") == first


def test_config_hash_changes_with_values(fit_dir, tmp_path):
    values = {"infectiousness_scale": 25.0, "seed_multiplier": 1.0, "ignition_offset": 0}
    assert render_hash(fit_dir, tmp_path / "out") != render_hash(fit_dir, tmp_path / "out", values)


def test_config_hash_changes_with_one_verbatim_byte(fit_dir, tmp_path):
    first = render_hash(fit_dir, tmp_path / "out")
    data = bytearray(BINARY_TEMPLATE[1])
    data[100] ^= 1
    (fit_dir.template_dir / BINARY_TEMPLATE[0]).write_bytes(bytes(data))
    assert render_hash(fit_dir, tmp_path / "out") != first


def test_config_hash_changes_with_file_path(fit_dir, tmp_path):
    first = render_hash(fit_dir, tmp_path / "out")
    (fit_dir.template_dir / "notes.txt").rename(fit_dir.template_dir / "notes2.txt")
    assert render_hash(fit_dir, tmp_path / "out") != first


def test_render_out_prints_config_hash(fit_dir, tmp_path, capsys):
    out_dir = tmp_path / "out"
    assert main(["render", str(fit_dir.fit_path), "--out", str(out_dir)]) == 0
    assert f"config hash {renderer.config_hash(out_dir)}" in capsys.readouterr().out


@pytest.mark.parametrize(
    "date, offset, expected",
    [
        ("2020-02-28", 2, "2020-03-01"),
        ("2020-03-01", -1, "2020-02-29"),
        ("2020-02-28 09:30", 3, "2020-03-02 09:30"),
        ("2020-02-28", 0, "2020-02-28"),
    ],
    ids=["date leap year", "negative", "date and time", "zero"],
)
def test_shift_days_shifts_and_keeps_format(fit_dir, tmp_path, date, offset, expected):
    fit_dir.write_template("disease/disease.yaml", (
        "a: {{ infectiousness_scale }}\n"
        f"start: \"{{{{ '{date}' | shift_days(ignition_offset) }}}}\"\n"
    ))
    spec = fit_spec.load(fit_dir.fit_path)
    values = {**spec.initial_values(), "ignition_offset": offset}
    renderer.render(spec, values, RenderTarget.by_hand(spec, tmp_path / "out"))
    assert (tmp_path / "out/disease/disease.yaml").read_text().splitlines()[1] == f'start: "{expected}"'


@pytest.mark.parametrize(
    "expression, message",
    [
        ("'2020-02-28' | shift_days(1.5)", "integer"),
        ("'2020-02-28' | shift_days(2.0)", "integer"),
        ("'2020-02-28' | shift_days(true)", "integer"),
        ("'2020-02-28' | shift_days('2')", "integer"),
        ("'28/02/2020' | shift_days(1)", "YYYY-MM-DD"),
    ],
    ids=["fraction", "whole float", "bool", "string", "bad date"],
)
def test_shift_days_rejects_bad_input(fit_dir, capsys, expression, message):
    fit_dir.write_template("disease/disease.yaml", (
        "a: {{ infectiousness_scale }}\n"
        "b: {{ ignition_offset }}\n"
        f"start: \"{{{{ {expression} }}}}\"\n"
    ))
    assert validate(fit_dir) != 0
    error = capsys.readouterr().err
    assert "disease/disease.yaml" in error and "shift_days" in error and message in error
