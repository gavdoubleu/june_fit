"""Minimiser: an Optuna Study on a JournalStorage file, driven by ask and tell."""

from __future__ import annotations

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


def build_sampler(spec: FitSpec, seed_offset: int = 0) -> optuna.samplers.BaseSampler:
    """Sampler by class name from optuna.samplers; seeded with the fit seed unless sampler_kwargs set one.

    seed_offset is added to the seed, so a resumed Study does not replay the random draws of its first start.
    """
    sampler_class = getattr(optuna.samplers, spec.minimiser.sampler, None)
    if not (inspect.isclass(sampler_class) and issubclass(sampler_class, optuna.samplers.BaseSampler)):
        raise MinimiserError(f"minimiser.sampler: no Optuna sampler called {spec.minimiser.sampler!r}")
    kwargs = dict(spec.minimiser.sampler_kwargs)
    if "seed" in inspect.signature(sampler_class).parameters:
        kwargs.setdefault("seed", spec.seed)
        if kwargs["seed"] is not None:
            kwargs["seed"] += seed_offset
    try:
        return sampler_class(**kwargs)
    except TypeError as error:
        raise MinimiserError(f"minimiser.sampler_kwargs rejected by {spec.minimiser.sampler}: {error}") from error


class Minimiser:
    def __init__(self, spec: FitSpec, study_name: str):
        journal_path = str(spec.paths.trial_root / JOURNAL_FILE)
        storage = JournalStorage(JournalFileBackend(journal_path, lock_obj=JournalFileOpenLock(journal_path)))
        optuna.logging.set_verbosity(optuna.logging.WARNING)
        self.study = optuna.create_study(
            study_name=study_name,
            storage=storage,
            sampler=build_sampler(spec),
            direction="minimize",
            load_if_exists=True,
        )
        if trial_count := len(self.study.get_trials(deepcopy=False)):
            self.study.sampler = build_sampler(spec, seed_offset=trial_count)
        self.distributions = distributions(spec)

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
