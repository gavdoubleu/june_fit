"""TrialDir: the one place a Trial dir's layout and filenames are decided."""

import pytest

from june_fit import fit_spec
from june_fit.backends import JobFiles
from june_fit.trial_dir import TrialDir, unrecorded_after


@pytest.fixture
def spec(fit_dir):
    return fit_spec.load(fit_dir.fit_path)


def test_trial_dir_layout_is_pinned(spec):
    trial_dir = TrialDir.of(spec, 7)
    root = spec.paths.trial_root / "trial-0007"
    assert trial_dir.path == root
    assert trial_dir.name == "trial-0007"
    assert trial_dir.config_dir == root / "config"
    assert trial_dir.job_script == root / "job.sh"
    assert trial_dir.manifest == root / "manifest.json"
    assert trial_dir.result == root / "result.json"
    assert trial_dir.exit_codes == root / "exit_codes.json"
    assert trial_dir.stdout == root / "job.out"
    assert trial_dir.stderr == root / "job.err"
    assert trial_dir.log_files == (root / "job.err", root / "job.out")
    assert trial_dir.job_files() == JobFiles(
        script=root / "job.sh", stdout=root / "job.out", stderr=root / "job.err", exit_codes=root / "exit_codes.json"
    )


def test_rescore_dir_sits_under_the_trial_dir_per_evaluator(spec):
    root = spec.paths.trial_root / "trial-0007" / "rescore" / "abc123"
    rescore_dir = TrialDir.of(spec, 7).rescore("abc123")
    assert rescore_dir.path == root
    assert rescore_dir.result == root / "result.json"
    assert rescore_dir.job_files() == JobFiles(
        script=root / "job.sh", stdout=root / "job.out", stderr=root / "job.err", exit_codes=root / "exit_codes.json"
    )


def test_trial_dir_is_a_value_that_need_not_exist(spec):
    assert TrialDir.of(spec, 3) == TrialDir.of(spec, 3)
    assert not TrialDir.of(spec, 3).path.exists()


def test_unrecorded_after_yields_existing_dirs_after_last_recorded(spec):
    for trial_number in (1, 2, 4, 5):
        TrialDir.of(spec, trial_number).path.mkdir(parents=True)
    assert list(unrecorded_after(spec, 1)) == [TrialDir.of(spec, 2)]


def test_unrecorded_after_stops_at_first_gap(spec):
    TrialDir.of(spec, 5).path.mkdir(parents=True)
    assert list(unrecorded_after(spec, 3)) == []


def test_unrecorded_after_with_nothing_recorded_starts_at_trial_one(spec):
    for trial_number in (1, 2):
        TrialDir.of(spec, trial_number).path.mkdir(parents=True)
    assert list(unrecorded_after(spec, 0)) == [TrialDir.of(spec, 1), TrialDir.of(spec, 2)]
