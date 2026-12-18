"""End-to-end behaviour of `fit --new-study --seed-from EARLIER --seed-at NAME=VALUE`: one Fit seeding another
that adds a Fit parameter, has its own templates and trial_root, and may change bounds at the same time."""

import json
import shutil

import optuna
import pytest
import yaml
from optuna.storages.journal import JournalFileBackend, JournalStorage

from june_fit.cli import main
from june_fit.trial_lifecycle.seeding import config_difference
from june_fit.trial_store import TrialStore
from test_fit import write_model_fit
from test_rescore import NEW_EVALUATOR_SCRIPT
from test_resume import start_fitter, wait_for_runs, write_logging_fit

# The earlier template says `x: {{ x }}` and `k: {{ k }}`; at factor 1 this is the same model, in another layout.
SECOND_TEMPLATE = "# factor scales x\nx:   {{ x * factor }}\nk: {{ k }}\n"
SEED_AT = ["--seed-at", "factor=1"]


def read_yaml(path):
    return yaml.safe_load(path.read_text())


def write_second_fit(first, template=SECOND_TEMPLATE, change=None):
    """A Fit beside first, with the Fit parameter `factor` added and its own templates and trial_root."""
    root = first.parent
    shutil.copytree(root / "templates", root / "templates_second")
    (root / "templates_second" / "model.yaml").write_text(template)
    fit = read_yaml(first)
    fit.update(name="second", templates="templates_second", trial_root="trials_second")
    fit["params"]["factor"] = {"bounds": [0.5, 5.0], "scale": "log", "initial": 2.0}
    fit["minimiser"]["n_trials"] = 2
    if change is not None:
        change(fit)
    path = root / "fit_second.yaml"
    path.write_text(yaml.safe_dump(fit, sort_keys=False))
    return path


def seeded_fit(second, first, *options):
    return main(["fit", str(second), "--new-study", "--seed-from", str(first), *options])


def second_study(second, name="second"):
    journal = str(second.parent / "trials_second" / "study.journal")
    return optuna.load_study(study_name=name, storage=JournalStorage(JournalFileBackend(journal)))


def second_rows(second):
    with TrialStore(second.parent / "trials_second") as store:
        return store.trials()


def first_losses(first):
    with TrialStore(first.parent / "trials") as store:
        return [(trial.params, store.told_loss(trial.id)) for trial in store.trials()]


def files_of(root):
    return {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in root.rglob("*") if path.is_file()}


def assert_refused(second, capsys, *expected):
    error = capsys.readouterr().err
    for text in expected:
        assert text in error
    assert second_rows(second) == []
    assert not (second.parent / "trials_second" / "study.journal").exists(), "no Study is started"


@pytest.fixture
def first(tmp_path, capsys):
    """A finished 4-Trial Fit of x and k."""
    path = write_model_fit(tmp_path, n_trials=4)
    assert main(["fit", str(path)]) == 0
    capsys.readouterr()
    return path


def test_first_study_is_seeded_from_the_earlier_fit_at_the_stated_value(first, capsys):
    second = write_second_fit(first)

    assert seeded_fit(second, first, *SEED_AT) == 0

    assert "new Study 'second': seeded 4 Trial(s) of Fit 'toy'" in capsys.readouterr().out
    trials = second_study(second).trials
    assert [(trial.params, trial.value) for trial in trials[:4]] == [
        ({**params, "factor": 1.0}, loss) for params, loss in first_losses(first)
    ]
    rows = second_rows(second)
    assert [row.trial_number for row in rows] == [1, 2], "seeds are no Trials of the new Fit"
    assert rows[0].params == {"x": 0.9, "k": 8, "factor": 2.0}, "the smoke run uses the initial values"
    assert main(["fit", str(second)]) == 0, "plain fit resumes the seeded Study"


def test_the_earlier_fit_is_left_untouched(first):
    second = write_second_fit(first)
    before = files_of(first.parent / "trials")
    assert seeded_fit(second, first, *SEED_AT) == 0
    assert files_of(first.parent / "trials") == before


def test_trials_outside_narrowed_bounds_are_counted_not_seeded(first, capsys):
    outside = [params for params, _ in first_losses(first) if params["x"] > 0.89]
    assert 0 < len(outside) < 4
    second = write_second_fit(first, change=lambda fit: fit["params"]["x"].update(bounds=[0.0, 0.89], initial=0.5))

    assert seeded_fit(second, first, *SEED_AT) == 0

    output = capsys.readouterr().out
    assert f"seeded {4 - len(outside)} Trial(s)" in output
    assert f"not seeded: {len(outside)} outside the current bounds" in output


def test_a_stated_value_at_which_the_model_differs_is_refused(first, capsys):
    second = write_second_fit(first)
    assert seeded_fit(second, first, "--seed-at", "factor=2") == 1
    assert_refused(second, capsys, "Trial 1", "model.yaml: x: '1.8', but it ran with '0.9'")


def test_every_trial_is_compared_not_only_the_first(first, capsys):
    """The first Trial ran x=0.9, which this template reproduces; the others' x is capped."""
    second = write_second_fit(first, template="x: {{ [x * factor, 0.9] | max }}\nk: {{ k }}\n")
    assert seeded_fit(second, first, *SEED_AT) == 1
    assert_refused(second, capsys, "is not the model run it was")


def test_a_fixed_value_changed_in_the_templates_is_refused(first, capsys):
    second = write_second_fit(first, template=SECOND_TEMPLATE + "extra: 3\n")
    assert seeded_fit(second, first, *SEED_AT) == 1
    assert_refused(second, capsys, "3 entries, but it ran with 2")


def test_configs_changed_since_the_trial_ran_are_refused(first, capsys):
    second = write_second_fit(first)
    (first.parent / "trials" / "trial-0002" / "config" / "model.yaml").write_text("x: 1\nk: 1\n")
    assert seeded_fit(second, first, *SEED_AT) == 1
    assert_refused(second, capsys, "Trial 2", "changed since it ran")


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda fit: fit.update(run=fit["run"] + " --verbose"), "run command differs"),
        (lambda fit: fit["run_vars"].update(python="python3"), "run command differs"),
        (lambda fit: fit.update(seed=8), "seed or seed_policy differs"),
        (lambda fit: fit["params"]["k"].update(type="float"), "'k' changed scale or type"),
        (lambda fit: fit.update(workdir="templates_second/.."), None),
        (lambda fit: fit.update(workdir="elsewhere"), "another workdir"),
    ],
)
def test_other_differences_between_the_specs(first, capsys, change, message):
    (first.parent / "elsewhere").mkdir()
    second = write_second_fit(first, change=change)
    if message is None:  # the same workdir, spelled differently
        assert seeded_fit(second, first, *SEED_AT) == 0
    else:
        assert seeded_fit(second, first, *SEED_AT) == 1
        assert_refused(second, capsys, message)


@pytest.mark.parametrize(
    "options, message",
    [
        ([], "state their value in those Trials with --seed-at"),
        (["--seed-at", "x=1"], "must name exactly the Fit parameters"),
        ([*SEED_AT, "--seed-at", "other=1"], "must name exactly the Fit parameters"),
        (["--seed-at", "factor=0.1"], "outside its bounds"),
        (["--seed-at", "factor=nan"], "outside its bounds"),
    ],
)
def test_seed_at_must_give_a_usable_value_for_each_added_parameter(first, capsys, options, message):
    second = write_second_fit(first)
    assert seeded_fit(second, first, *options) == 1
    assert_refused(second, capsys, message)


@pytest.mark.parametrize(
    "options",
    [["--new-study", *SEED_AT], ["--new-study", "--seed-from", "fit.yaml", "--seed-at", "factor"],
     ["--new-study", "--seed-from", "fit.yaml", *SEED_AT, *SEED_AT]],
)
def test_malformed_seed_at_is_a_usage_error(first, options):
    with pytest.raises(SystemExit):
        main(["fit", str(first), *options])


def test_scores_by_another_evaluator_are_not_seeded(first, capsys):
    second = write_second_fit(first)
    (first.parent / "evaluate.py").write_text(NEW_EVALUATOR_SCRIPT)
    assert seeded_fit(second, first, *SEED_AT) == 1
    assert_refused(second, capsys, "4 complete Trial(s)", "run rescore on it first")

    assert main(["rescore", str(first)]) == 0
    assert seeded_fit(second, first, *SEED_AT) == 0
    assert "seeded 4 Trial(s)" in capsys.readouterr().out


def test_an_earlier_fit_not_yet_started_is_refused(tmp_path, capsys):
    first = write_model_fit(tmp_path)
    second = write_second_fit(first)
    assert seeded_fit(second, first, *SEED_AT) == 1
    assert_refused(second, capsys, "no Trial database")
    assert not (tmp_path / "trials").exists()


def test_a_fit_in_another_trial_root_differing_only_in_bounds_needs_no_seed_at(first, capsys):
    second = first.parent / "fit_second.yaml"
    fit = read_yaml(first)
    fit.update(name="second", trial_root="trials_second")
    fit["params"]["x"]["bounds"] = [-1.0, 1.0]
    second.write_text(yaml.safe_dump(fit, sort_keys=False))
    assert seeded_fit(second, first) == 0
    assert "seeded 4 Trial(s) of Fit 'toy'" in capsys.readouterr().out


def test_a_later_study_takes_both_its_own_trials_and_the_earlier_fits(first, capsys):
    second = write_second_fit(first)
    assert seeded_fit(second, first, *SEED_AT) == 0
    capsys.readouterr()
    assert seeded_fit(second, first, *SEED_AT) == 0
    output = capsys.readouterr().out
    assert "seeded 4 Trial(s) of Fit 'toy'" in output and "new Study 'second-2': seeded 2 Trial(s) scored" in output
    assert len(second_study(second, "second-2").trials) == 4 + 2 + 2


def test_a_parameter_added_within_one_trial_database(first, capsys):
    second = write_second_fit(first, change=lambda fit: fit.update(name="toy", trial_root="trials"))
    assert seeded_fit(second, first, *SEED_AT) == 0
    assert "new Study 'toy-2': seeded 4 Trial(s)" in capsys.readouterr().out


def test_warns_when_seeds_use_up_the_samplers_random_startup(first, capsys):
    def startup(count):
        return lambda fit: fit["minimiser"].update(sampler_kwargs={"n_startup_trials": count})

    second = write_second_fit(first, change=startup(4))
    assert seeded_fit(second, first, *SEED_AT) == 0
    assert "n_startup_trials to 4 plus their number" in capsys.readouterr().out
    fit = read_yaml(second)
    startup(20)(fit)
    second.write_text(yaml.safe_dump(fit, sort_keys=False))
    assert seeded_fit(second, first, *SEED_AT) == 0
    assert "n_startup_trials" not in capsys.readouterr().out


def test_seeds_from_a_fit_that_is_still_running(tmp_path, capsys):
    first = write_logging_fit(tmp_path, n_trials=4, sleeps={"trial-0001": 0.1, "default": 3})
    original = (tmp_path / "templates" / "model.yaml").read_text()
    second = write_second_fit(first, template=original.replace("{{ x }}", "{{ x * factor }}"))
    fitter = start_fitter(first)
    try:
        wait_for_runs(tmp_path, 2)  # the first Trial is complete, the next one running
        snapshot = json.loads((tmp_path / "trials" / "status.json").read_text())
        assert "complete" in {trial["state"] for trial in snapshot["trials"]}
        assert seeded_fit(second, first, *SEED_AT) == 0
        output = capsys.readouterr().out
        assert "seeded 1 Trial(s) of Fit" in output and "still running there" in output
    finally:
        fitter.communicate(timeout=60)
    assert fitter.returncode == 0, "the earlier Fit is not disturbed"


@pytest.mark.parametrize(
    "ran, new, same",
    [
        ("a: 1.0 # note\n", "a:   1\n", True),
        ("a: 'b'\n", "a: b\n", True),
        ("a: {b: 1}\n", "a:\n  b: 1\n", True),
        ("a: 1\n", "a: true\n", False),
        ("a: 1\n", "a: '1'\n", False),
        ("a: 8\n", "a: 010\n", False),
        ("a: 0.3\n", "a: 0.30000000000000004\n", False),
        ("a: 9007199254740992\n", "a: 9007199254740993\n", False),
        ("a: 1\nb: 2\n", "b: 2\na: 1\n", False),
        ("a: 1\na: 2\n", "a: 3\na: 2\n", False),
        ("a: [1, 2]\n", "a: [1, 3]\n", False),
        ("a: []\n", "a: {}\n", False),
        ("", "a: 1\n", False),
    ],
)
def test_yaml_is_compared_by_what_a_model_could_read(tmp_path, ran, new, same):
    for name, text in (("ran", ran), ("new", new)):
        (tmp_path / name).mkdir()
        (tmp_path / name / "model.yaml").write_text(text)
    assert (config_difference(tmp_path / "ran", tmp_path / "new") is None) == same


def test_other_files_are_compared_by_bytes(tmp_path):
    for name, text in (("ran", "a,1\n"), ("new", "a,1.0\n")):
        (tmp_path / name).mkdir()
        (tmp_path / name / "seeds.csv").write_text(text)
    assert config_difference(tmp_path / "ran", tmp_path / "new") == "seeds.csv differs"
