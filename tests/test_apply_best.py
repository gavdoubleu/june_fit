"""`june-fit apply-best --out DIR` and `render --out DIR --trial N`: re-render a Trial's values by hand."""

import json
import os
from pathlib import Path

import pytest

from june_fit import renderer
from june_fit.cli import main
from test_fit import write_model_fit

PATHS_TEMPLATE = "model: {{ config_dir }}/model.yaml\nrun_dir: {{ trial_dir }}\nseed: {{ seed }}\ntrial: {{ trial_id }}\n"


@pytest.fixture(scope="module")
def finished_fit(tmp_path_factory) -> Path:
    """A complete fit whose templates use every built-in."""
    fit_path = write_model_fit(tmp_path_factory.mktemp("apply_best_fit"))
    (fit_path.parent / "templates" / "paths.yaml").write_text(PATHS_TEMPLATE)
    assert main(["fit", str(fit_path)]) == 0
    return fit_path


def best_json(capsys, fit_path) -> dict:
    capsys.readouterr()
    assert main(["best", str(fit_path), "--json"]) == 0
    return json.loads(capsys.readouterr().out)["best"]


def trial_dir(fit_path: Path, trial_number: int) -> Path:
    return fit_path.parent / "trials" / f"trial-{trial_number:04d}"


def assert_same_config_apart_from_paths(rendered_dir: Path, fit_path: Path, trial_number: int) -> None:
    """rendered_dir holds Trial trial_number's config, with its built-in paths pointing at rendered_dir."""
    original_trial_dir = trial_dir(fit_path, trial_number)
    original_config = original_trial_dir / "config"
    original_files = sorted(path.relative_to(original_config) for path in original_config.rglob("*") if path.is_file())
    rendered_files = sorted(path.relative_to(rendered_dir) for path in rendered_dir.rglob("*") if path.is_file())
    assert rendered_files == original_files
    for relative_path in original_files:
        expected = (
            (original_config / relative_path)
            .read_text()
            .replace(str(original_config), str(rendered_dir))
            .replace(str(original_trial_dir), str(rendered_dir))
        )
        assert (rendered_dir / relative_path).read_text() == expected, relative_path


def test_apply_best_renders_best_trial_config_into_out_dir(finished_fit, tmp_path, capsys):
    best = best_json(capsys, finished_fit)
    out_dir = tmp_path / "best"
    assert main(["apply-best", str(finished_fit), "--out", str(out_dir)]) == 0
    assert f"trial {best['trial_number']}" in capsys.readouterr().out
    assert_same_config_apart_from_paths(out_dir, finished_fit, best["trial_number"])
    assert f"model: {out_dir}/model.yaml\n" in (out_dir / "paths.yaml").read_text()


def test_apply_best_refuses_non_empty_out_dir(finished_fit, tmp_path, capsys):
    out_dir = tmp_path / "best"
    out_dir.mkdir()
    (out_dir / "old.txt").write_text("keep me\n")
    assert main(["apply-best", str(finished_fit), "--out", str(out_dir)]) == 1
    error = capsys.readouterr().err
    assert "not empty" in error and "remove it first" in error
    assert [path.name for path in out_dir.iterdir()] == ["old.txt"]


def test_apply_best_without_scored_trial_fails(tmp_path, capsys):
    fit_path = write_model_fit(tmp_path / "fit")
    assert main(["fit", str(fit_path)]) == 0
    (fit_path.parent / "evaluate.py").write_text("# changed evaluator\n" + (fit_path.parent / "evaluate.py").read_text())
    assert main(["apply-best", str(fit_path), "--out", str(tmp_path / "best")]) == 1
    assert "no complete Trial scored" in capsys.readouterr().err
    assert not (tmp_path / "best").exists()


def test_apply_best_evaluator_id_option(finished_fit, tmp_path, capsys):
    assert main(["apply-best", str(finished_fit), "--out", str(tmp_path / "best"), "--evaluator-id", "nope"]) == 1
    assert "nope" in capsys.readouterr().err


@pytest.mark.parametrize("trial_number", [1, 4])
def test_render_trial_reproduces_trial_params(finished_fit, tmp_path, trial_number):
    out_dir = tmp_path / "trial"
    assert main(["render", str(finished_fit), "--out", str(out_dir), "--trial", str(trial_number)]) == 0
    assert_same_config_apart_from_paths(out_dir, finished_fit, trial_number)


def test_render_without_trial_uses_initial_values(finished_fit, tmp_path):
    out_dir = tmp_path / "initial"
    assert main(["render", str(finished_fit), "--out", str(out_dir)]) == 0
    assert (out_dir / "model.yaml").read_text() == (trial_dir(finished_fit, 1) / "config" / "model.yaml").read_text()
    assert "trial: render\n" in (out_dir / "paths.yaml").read_text()


def test_render_unknown_trial_fails(finished_fit, tmp_path, capsys):
    assert main(["render", str(finished_fit), "--out", str(tmp_path / "trial"), "--trial", "99"]) == 1
    assert "no Trial 99" in capsys.readouterr().err
    assert not (tmp_path / "trial").exists()


def test_apply_best_refuses_existing_trial_dir(finished_fit, capsys):
    out_dir = trial_dir(finished_fit, 1)
    before = sorted(path.name for path in out_dir.iterdir())
    assert main(["apply-best", str(finished_fit), "--out", str(out_dir)]) == 1
    assert "inside trial_root" in capsys.readouterr().err
    assert sorted(path.name for path in out_dir.iterdir()) == before


@pytest.mark.parametrize("relative_out", ["trials/trial-0099", "trials/new"])
def test_apply_best_refuses_new_dir_inside_trial_root(finished_fit, relative_out, capsys):
    out_dir = finished_fit.parent / relative_out
    assert main(["apply-best", str(finished_fit), "--out", str(out_dir)]) == 1
    assert "inside trial_root" in capsys.readouterr().err
    assert not out_dir.exists()


def test_apply_best_refuses_dir_inside_template_dir(finished_fit, capsys):
    template_dir = finished_fit.parent / "templates"
    before = {path: path.read_bytes() for path in template_dir.rglob("*") if path.is_file()}
    assert main(["apply-best", str(finished_fit), "--out", str(template_dir / "best")]) == 1
    assert "inside the template dir" in capsys.readouterr().err
    assert {path: path.read_bytes() for path in template_dir.rglob("*") if path.is_file()} == before
    assert not (template_dir / "best").exists()


def test_apply_best_refuses_changed_spec(tmp_path, capsys):
    fit_path = write_model_fit(tmp_path / "fit")
    assert main(["fit", str(fit_path)]) == 0
    template = fit_path.parent / "templates" / "model.yaml"
    template.write_text(template.read_text() + "# edited after the fit\n")
    out_dir = tmp_path / "best"
    assert main(["apply-best", str(fit_path), "--out", str(out_dir)]) == 1
    assert "spec hash" in capsys.readouterr().err
    assert not out_dir.exists()


def test_apply_best_unreadable_out_dir_is_clean_error(finished_fit, tmp_path, capsys):
    out_dir = tmp_path / "locked"
    out_dir.mkdir()
    out_dir.chmod(0)
    try:
        if os.access(out_dir, os.R_OK):
            pytest.skip("running with privileges that ignore permissions")
        assert main(["apply-best", str(finished_fit), "--out", str(out_dir)]) == 1
        assert "cannot read output dir" in capsys.readouterr().err
    finally:
        out_dir.chmod(0o700)


def test_swap_keeps_dir_filled_during_render(tmp_path):
    staging = tmp_path / "staging"
    staging.mkdir()
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    (out_dir / "arrived.txt").write_text("written by another process\n")
    with pytest.raises(renderer.RenderError, match="became non-empty"):
        renderer.swap_into_place(staging, out_dir)
    assert (out_dir / "arrived.txt").read_text() == "written by another process\n"
