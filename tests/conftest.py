"""Shared fixture: a small, valid fit directory written into tmp_path."""

from pathlib import Path

import pytest
import yaml

GOOD_FIT = {
    "name": "toy_fit",
    "templates": "templates",
    "render_glob": ["**/*.yaml", "*.csv"],
    "seed": 42,
    "params": {
        "infectiousness_scale": {"bounds": [20.0, 60.0], "scale": "linear", "initial": 39.8},
        "seed_multiplier": {"bounds": [0.1, 10.0], "scale": "log", "initial": 1.0},
        "ignition_offset": {"bounds": [-10, 10], "type": "int", "initial": 0},
    },
    "run_vars": {"world": "/nobackup/worlds/england.h5"},
    "run": "disease_sim --config {config_dir}/simulation.yaml --world {world} --seed {seed}",
    "evaluate": "python evaluate.py --run-dir {trial_dir} --out {trial_dir}/result.json",
}

TEMPLATES = {
    "simulation.yaml": (
        "time:\n  start_date: 2020-02-28\n"
        "config_paths:\n"
        '  disease_file: "{{ config_dir }}/disease/disease.yaml"\n'
        '  seeds_file: "{{ config_dir }}/infection_seeds.csv"\n'
        "world: {{ world }}\n"
    ),
    "disease/disease.yaml": (
        "max_infectiousness: {{ infectiousness_scale }}\n"
        "asymptomatic_scale: {{ (0.8 * infectiousness_scale) | round(4) }}\n"
        "offset: {{ ignition_offset }}\n"
    ),
    "infection_seeds.csv": "date,cases\n2020-02-28,{{ (12 * seed_multiplier) | round(2) }}\n",
    "notes.txt": "Not in render_glob: {{ kept_verbatim }}\n",
}
BINARY_TEMPLATE = ("lookup.h5", bytes(range(256)) * 4)


class FitDir:
    """A fit directory on disk whose fit.yaml and templates tests can edit."""

    def __init__(self, root: Path):
        self.root = root
        self.fit_path = root / "fit.yaml"
        self.template_dir = root / "templates"
        self.template_dir.mkdir(parents=True)
        self.write_fit(GOOD_FIT)
        for relative_path, text in TEMPLATES.items():
            self.write_template(relative_path, text)
        (self.template_dir / BINARY_TEMPLATE[0]).write_bytes(BINARY_TEMPLATE[1])

    def write_fit(self, fit: dict) -> None:
        self.fit_path.write_text(yaml.safe_dump(fit, sort_keys=False))

    def edit_fit(self, change) -> None:
        fit = yaml.safe_load(self.fit_path.read_text())
        change(fit)
        self.write_fit(fit)

    def write_template(self, relative_path: str, text: str) -> None:
        path = self.template_dir / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


@pytest.fixture
def fit_dir(tmp_path) -> FitDir:
    return FitDir(tmp_path / "fit")
