"""Minimiser: an Optuna Study on a JournalStorage file, driven by ask and tell."""

from __future__ import annotations

import hashlib
import inspect
from typing import Any

import optuna
from optuna.distributions import BaseDistribution, FloatDistribution, IntDistribution
from optuna.storages.journal import JournalFileBackend, JournalFileOpenLock, JournalStorage
from optuna.trial import TrialState

from june_fit.fit_spec import FitSpec

JOURNAL_FILE = "study.journal"


class MinimiserError(Exception):
    pass


def distributions(spec: FitSpec) -> dict[str, BaseDistribution]:
    """Fixed search space: float or int, linear or log, per Fit parameter."""
    return {
        name: (IntDistribution if parameter.type == "int" else FloatDistribution)(
            parameter.lower, parameter.upper, log=parameter.scale == "log"
        )
        for name, parameter in spec.parameters.items()
    }


def build_sampler(spec: FitSpec, study_name: str, trial_count: int) -> optuna.samplers.BaseSampler:
    """Sampler by class name from optuna.samplers; seeded with the fit seed unless sampler_kwargs set one.

    The seed is set per Study and per open: hashed with the Study's name and its trial count (seeds
    included), so no two Studies, nor two opens of one Study, share a random sequence; and the same
    history gives the same draws.
    """
    sampler_class = getattr(optuna.samplers, spec.minimiser.sampler, None)
    if not (inspect.isclass(sampler_class) and issubclass(sampler_class, optuna.samplers.BaseSampler)):
        raise MinimiserError(f"minimiser.sampler: no Optuna sampler called {spec.minimiser.sampler!r}")
    kwargs = dict(spec.minimiser.sampler_kwargs)
    if "seed" in inspect.signature(sampler_class).parameters:
        kwargs.setdefault("seed", spec.seed)
        if kwargs["seed"] is not None:
            kwargs["seed"] = study_seed(kwargs["seed"], study_name, trial_count)
    try:
        return sampler_class(**kwargs)
    except TypeError as error:
        raise MinimiserError(f"minimiser.sampler_kwargs rejected by {spec.minimiser.sampler}: {error}") from error


def startup_trials(spec: FitSpec) -> int | None:
    """How many complete trials, seeds included, the sampler wants before it starts modelling; None if it has no such phase."""
    parameter = inspect.signature(getattr(optuna.samplers, spec.minimiser.sampler)).parameters.get("n_startup_trials")
    return None if parameter is None else spec.minimiser.sampler_kwargs.get("n_startup_trials", parameter.default)


def study_seed(seed: int, study_name: str, trial_count: int) -> int:
    """A sampler seed below 2**32 (numpy RandomState's limit) for one open of one Study."""
    digest = hashlib.sha256(f"{seed}:{study_name}:{trial_count}".encode()).digest()
    return int.from_bytes(digest[:4], "big")


def journal_storage(spec: FitSpec) -> JournalStorage:
    journal_path = str(spec.paths.trial_root / JOURNAL_FILE)
    return JournalStorage(JournalFileBackend(journal_path, lock_obj=JournalFileOpenLock(journal_path)))


def discard_study(spec: FitSpec, study_name: str) -> bool:
    """Delete study_name from the journal if it is there; whether it was."""
    storage = journal_storage(spec)
    if study_name not in {summary.study_name for summary in optuna.get_all_study_summaries(storage)}:
        return False
    optuna.delete_study(study_name=study_name, storage=storage)
    return True


class Minimiser:
    def __init__(self, spec: FitSpec, study_name: str):
        optuna.logging.set_verbosity(optuna.logging.WARNING)
        self.study = optuna.create_study(
            study_name=study_name,
            storage=journal_storage(spec),
            sampler=build_sampler(spec, study_name, trial_count=0),
            direction="minimize",
            load_if_exists=True,
        )
        if trial_count := len(self.study.get_trials(deepcopy=False)):
            self.study.sampler = build_sampler(spec, study_name, trial_count)
        self.distributions = distributions(spec)

    def seed(self, seeds: list[tuple[dict[str, Any], float]]) -> None:
        """Add (params, loss) pairs as COMPLETE trials, in order, so the sampler starts from them."""
        self.study.add_trials(
            [
                optuna.trial.create_trial(params=params, distributions=self.distributions, value=loss)
                for params, loss in seeds
            ]
        )

    def ask(self, fixed_values: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
        """A new Optuna trial: sampled, or with fixed_values (a retry of a failed Trial)."""
        if fixed_values is not None:
            self.study.enqueue_trial(fixed_values)
        trial = self.study.ask(self.distributions)
        return trial.number, dict(trial.params)

    def fail_waiting(self) -> list[int]:
        """Fail every WAITING trial, so no later ask takes its params.

        ask(fixed_values) enqueues then asks: two journal writes. Only a crash between them leaves a
        trial WAITING, and the Trial it was meant for is asked afresh on restart.
        """
        failed = []
        while self.study.get_trials(deepcopy=False, states=(TrialState.WAITING,)):
            trial = self.study.ask()
            self.study.tell(trial.number, state=TrialState.FAIL)
            failed.append(trial.number)
        return failed

    def tell(self, optuna_trial_number: int, loss: float | None) -> None:
        """Report a loss, or None for a failed Trial (told as FAIL, never a penalty)."""
        if loss is None:
            self.study.tell(optuna_trial_number, state=TrialState.FAIL)
        else:
            self.study.tell(optuna_trial_number, loss)

    def running_numbers(self) -> set[int]:
        """Optuna trial numbers asked but never told."""
        return {trial.number for trial in self.study.get_trials(deepcopy=False, states=(TrialState.RUNNING,))}
