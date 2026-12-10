"""The fit token: one per Trial database, kept across resume, and part of every new job name."""

import json
import re

from june_fit.backends import LocalBackend
from june_fit.cli import main
from june_fit.trial_store import TrialStore
from test_fit import write_model_fit
from test_rescore import NEW_EVALUATOR_SCRIPT

TOKEN = re.compile(r"[0-9a-f]{6}")


def fit_token(trial_root):
    with TrialStore(trial_root) as store:
        return store.fit_token()


def drop_fit_token(trial_root) -> None:
    """Make the database look like one written before fit tokens existed."""
    with TrialStore(trial_root) as store:
        store.connection.execute("DROP TABLE fit")


def spy_on_job_names(monkeypatch) -> list[str]:
    names: list[str] = []
    submit = LocalBackend.submit

    def spied_submit(backend, job_files, job_name):
        names.append(job_name)
        return submit(backend, job_files, job_name)

    monkeypatch.setattr(LocalBackend, "submit", spied_submit)
    return names


# TrialStore


def test_new_database_gets_a_six_hex_token_and_its_creation_time(tmp_path):
    token = fit_token(tmp_path)
    assert TOKEN.fullmatch(token.token)
    assert token.created_at


def test_token_is_kept_when_the_database_is_opened_again(tmp_path):
    assert fit_token(tmp_path) == fit_token(tmp_path)


def test_database_without_a_token_gets_one_when_opened(tmp_path):
    fit_token(tmp_path)
    drop_fit_token(tmp_path)
    assert TOKEN.fullmatch(fit_token(tmp_path).token)


# Job names in a fit


def test_trial_and_rescore_job_names_carry_the_fit_token(tmp_path, monkeypatch, capsys):
    fit_path = write_model_fit(tmp_path, n_trials=2)
    names = spy_on_job_names(monkeypatch)
    assert main(["fit", str(fit_path)]) == 0
    token = fit_token(tmp_path / "trials").token
    with TrialStore(tmp_path / "trials") as store:
        assert [trial.job_name for trial in store.trials()] == [f"jf-toy-{token}-1", f"jf-toy-{token}-2"]
    manifest = json.loads((tmp_path / "trials" / "trial-0001" / "manifest.json").read_text())
    assert manifest["job_name"] == f"jf-toy-{token}-1"
    (tmp_path / "evaluate.py").write_text(NEW_EVALUATOR_SCRIPT)
    names.clear()
    assert main(["rescore", str(fit_path)]) == 0
    assert len(names) == 2
    assert all(re.fullmatch(rf"jf-toy-{token}-[12]-rescore-\w+", name) for name in names), names


def test_two_fits_with_one_name_in_different_trial_roots_get_different_tokens(tmp_path):
    tokens = set()
    for root in (tmp_path / "a", tmp_path / "b"):
        fit_path = write_model_fit(root, n_trials=1)
        assert main(["fit", str(fit_path)]) == 0
        tokens.add(fit_token(root / "trials").token)
    assert len(tokens) == 2


def test_token_and_creation_time_survive_resume(tmp_path):
    from test_resume import edit_fit

    fit_path = write_model_fit(tmp_path, n_trials=1)
    assert main(["fit", str(fit_path)]) == 0
    before = fit_token(tmp_path / "trials")
    edit_fit(fit_path, lambda fit: fit["minimiser"].update(n_trials=2))
    assert main(["fit", str(fit_path)]) == 0
    assert fit_token(tmp_path / "trials") == before
    with TrialStore(tmp_path / "trials") as store:
        assert store.trials()[1].job_name == f"jf-toy-{before.token}-2"


def test_resuming_a_database_from_before_tokens_keeps_its_job_names(tmp_path):
    from test_resume import edit_fit

    fit_path = write_model_fit(tmp_path, n_trials=1)
    assert main(["fit", str(fit_path)]) == 0
    with TrialStore(tmp_path / "trials") as store:
        store.connection.execute("UPDATE trials SET job_name = 'jf-toy-1'")
    drop_fit_token(tmp_path / "trials")
    edit_fit(fit_path, lambda fit: fit["minimiser"].update(n_trials=2))
    assert main(["fit", str(fit_path)]) == 0
    token = fit_token(tmp_path / "trials").token
    with TrialStore(tmp_path / "trials") as store:
        assert [trial.job_name for trial in store.trials()] == ["jf-toy-1", f"jf-toy-{token}-2"]
