"""The execution.slurm block: validated, kept out of the spec hash, and turned into sbatch flags."""

import pytest

from june_fit import fit_loop, fit_spec
from june_fit.backends import sbatch_flags
from june_fit.cli import main

FULL_SLURM = {
    "partition": "shared",
    "qos": "long",
    "account": "proj42",
    "time": "2-04:00:00",
    "nodes": 2,
    "ntasks": 64,
    "cpus_per_task": 1,
    "mem": "16G",
    "extra_args": ["--exclusive", "--constraint=intel"],
}


def use_slurm(**slurm):
    def change(fit):
        fit["execution"] = {"backend": "slurm", "slurm": {"time": "04:00:00", **slurm}}
    return change


def set_execution(block):
    def change(fit):
        fit["execution"] = block
    return change


def test_validate_accepts_full_slurm_block(fit_dir, capsys):
    fit_dir.edit_fit(use_slurm(**FULL_SLURM))
    assert main(["validate", str(fit_dir.fit_path)]) == 0
    spec = fit_spec.load(fit_dir.fit_path)
    assert spec.execution.backend == "slurm"
    assert spec.execution.slurm == fit_spec.SlurmSettings(
        partition="shared", qos="long", account="proj42", time="2-04:00:00", nodes=2, ntasks=64,
        cpus_per_task=1, mem="16G", extra_args=("--exclusive", "--constraint=intel"),
    )


def test_local_backend_has_no_slurm_settings(fit_dir):
    assert fit_spec.load(fit_dir.fit_path).execution.slurm is None


REJECTED = {
    "slurm without block": (set_execution({"backend": "slurm"}), "execution.slurm.time is required"),
    "slurm without time": (set_execution({"backend": "slurm", "slurm": {"partition": "shared"}}), "execution.slurm.time is required"),
    "slurm block on local": (
        set_execution({"backend": "local", "slurm": {"time": "01:00:00"}}),
        "execution.slurm is only allowed when execution.backend is slurm",
    ),
    "slurm block not mapping": (set_execution({"backend": "slurm", "slurm": ["time"]}), "execution.slurm must be a mapping"),
    "unknown slurm field": (use_slurm(walltime="01:00:00"), "execution.slurm: unknown field 'walltime'"),
    "time unquoted sexagesimal": (use_slurm(time=14400), "execution.slurm.time must be a quoted string"),
    "time malformed": (use_slurm(time="4 hours"), "execution.slurm.time must be a SLURM time"),
    "partition not string": (use_slurm(partition=5), "execution.slurm.partition must be a non-empty string"),
    "qos empty": (use_slurm(qos=""), "execution.slurm.qos must be a non-empty string"),
    "account not string": (use_slurm(account=["a"]), "execution.slurm.account must be a non-empty string"),
    "nodes not integer": (use_slurm(nodes="2"), "execution.slurm.nodes must be a positive integer"),
    "ntasks zero": (use_slurm(ntasks=0), "execution.slurm.ntasks must be a positive integer"),
    "cpus_per_task bool": (use_slurm(cpus_per_task=True), "execution.slurm.cpus_per_task must be a positive integer"),
    "mem float": (use_slurm(mem=1.5), "execution.slurm.mem must be"),
    "extra_args string": (use_slurm(extra_args="--exclusive"), "execution.slurm.extra_args must be a list of strings"),
    "extra_args non-string item": (use_slurm(extra_args=["--x", 3]), "execution.slurm.extra_args must be a list of strings"),
}


@pytest.mark.parametrize("case", REJECTED, ids=list(REJECTED))
def test_validate_rejects_bad_slurm_block(fit_dir, capsys, case):
    change, expected_message = REJECTED[case]
    fit_dir.edit_fit(change)
    assert main(["validate", str(fit_dir.fit_path)]) != 0
    assert expected_message in capsys.readouterr().err


def test_every_slurm_problem_reported_at_once(fit_dir):
    fit_dir.edit_fit(use_slurm(time=None, nodes=0, colour="red"))
    with pytest.raises(fit_spec.FitSpecError) as caught:
        fit_spec.load(fit_dir.fit_path)
    assert len(caught.value.problems) == 3


def test_mem_accepts_megabytes_as_integer(fit_dir):
    fit_dir.edit_fit(use_slurm(mem=4000))
    assert fit_spec.load(fit_dir.fit_path).execution.slurm.mem == 4000


def test_validate_warns_about_tmp_paths_on_slurm(fit_dir, capsys):
    assert str(fit_dir.root).startswith("/tmp/")  # pytest's tmp_path
    fit_dir.edit_fit(use_slurm())
    assert main(["validate", str(fit_dir.fit_path)]) == 0
    err = capsys.readouterr().err
    assert f"warning: trial_root {fit_dir.root / 'trials'} is under /tmp" in err
    assert f"warning: workdir {fit_dir.root} is under /tmp" in err


def test_no_tmp_warning_on_local(fit_dir, capsys):
    assert main(["validate", str(fit_dir.fit_path)]) == 0
    assert "warning" not in capsys.readouterr().err


def test_no_tmp_warning_for_shared_paths(fit_dir):
    fit_dir.edit_fit(lambda fit: fit.update(workdir="/srv", trial_root="/srv/jf-trials"))
    fit_dir.edit_fit(use_slurm())
    assert fit_spec.load(fit_dir.fit_path).warnings() == []


def test_tmp_prefix_is_a_path_not_a_string_prefix(fit_dir):
    fit_dir.edit_fit(lambda fit: fit.update(workdir="/tmpfs", trial_root="/tmpfs/trials"))
    fit_dir.edit_fit(use_slurm())
    assert fit_spec.load(fit_dir.fit_path).warnings() == []


def test_execution_settings_leave_spec_hash_unchanged(fit_dir):
    local_hash = fit_spec.load(fit_dir.fit_path).spec_hash()
    fit_dir.edit_fit(use_slurm(**FULL_SLURM))
    fit_dir.edit_fit(lambda fit: fit["execution"].update(max_concurrent=8, poll_interval=60))
    slurm_hash = fit_spec.load(fit_dir.fit_path).spec_hash()
    fit_dir.edit_fit(lambda fit: fit["execution"]["slurm"].update(time="5-00:00:00", mem="64G", ntasks=128))
    assert local_hash == slurm_hash == fit_spec.load(fit_dir.fit_path).spec_hash()


def test_each_field_maps_to_its_flag_in_order():
    settings = fit_spec.SlurmSettings(**{**FULL_SLURM, "extra_args": tuple(FULL_SLURM["extra_args"])})
    assert sbatch_flags(settings) == [
        "-p", "shared", "-q", "long", "-A", "proj42", "-t", "2-04:00:00", "-N", "2", "-n", "64", "-c", "1",
        "--mem", "16G", "--exclusive", "--constraint=intel",
    ]


def test_unset_fields_give_no_flag():
    assert sbatch_flags(fit_spec.SlurmSettings(time="30", mem=4000)) == ["-t", "30", "--mem", "4000"]


@pytest.mark.parametrize("time", ["30", "30:00", "04:00:00", "2-04", "2-04:30", "2-04:30:00", "UNLIMITED"])
def test_slurm_time_formats_accepted(fit_dir, time):
    fit_dir.edit_fit(use_slurm(time=time))
    assert fit_spec.load(fit_dir.fit_path).execution.slurm.time == time


class BackendReached(Exception):
    pass


def test_fit_prints_sbatch_flags_at_startup(fit_dir, monkeypatch):
    fit_dir.edit_fit(use_slurm(partition="shared", extra_args=["--comment=a b"]))
    fit_dir.edit_fit(lambda fit: fit.setdefault("minimiser", {}).update(n_trials=1))
    monkeypatch.setattr(fit_loop, "make_backend", lambda *args, **kwargs: (_ for _ in ()).throw(BackendReached()))
    lines = []
    with pytest.raises(BackendReached):
        fit_loop.run_fit(fit_spec.load(fit_dir.fit_path), report=lines.append)
    assert "sbatch flags: -p shared -t 04:00:00 '--comment=a b'" in lines


def test_validate_prints_sbatch_flags(fit_dir, capsys):
    fit_dir.edit_fit(use_slurm(qos="long"))
    assert main(["validate", str(fit_dir.fit_path)]) == 0
    assert "sbatch flags: -q long -t 04:00:00" in capsys.readouterr().out


def test_local_fit_prints_no_sbatch_flags(fit_dir, monkeypatch):
    fit_dir.edit_fit(lambda fit: fit.setdefault("minimiser", {}).update(n_trials=1))
    monkeypatch.setattr(fit_loop, "make_backend", lambda *args, **kwargs: (_ for _ in ()).throw(BackendReached()))
    lines = []
    with pytest.raises(BackendReached):
        fit_loop.run_fit(fit_spec.load(fit_dir.fit_path), report=lines.append)
    assert not any("sbatch" in line for line in lines)


# rescore_execution (Phase 10)

RESCORE_SLURM = {"backend": "slurm", "max_concurrent": 4, "slurm": {"time": "00:20:00", "cpus_per_task": 1}}


def use_rescore_execution(block):
    def change(fit):
        fit["rescore_execution"] = block
    return change


def test_rescore_execution_is_parsed_like_execution(fit_dir):
    fit_dir.edit_fit(use_slurm(qos="long"))
    fit_dir.edit_fit(use_rescore_execution(RESCORE_SLURM))
    spec = fit_spec.load(fit_dir.fit_path)
    assert spec.rescore_execution == fit_spec.Execution(
        backend="slurm", max_concurrent=4, slurm=fit_spec.SlurmSettings(time="00:20:00", cpus_per_task=1)
    )
    assert spec.rescore_with() == spec.rescore_execution


def test_without_rescore_execution_rescore_uses_execution_in_full(fit_dir):
    fit_dir.edit_fit(use_slurm(qos="long"))
    spec = fit_spec.load(fit_dir.fit_path)
    assert spec.rescore_execution is None
    assert spec.rescore_with() == spec.execution


def test_rescore_execution_fields_are_never_merged_from_execution(fit_dir):
    fit_dir.edit_fit(use_slurm(qos="long", partition="shared"))
    fit_dir.edit_fit(lambda fit: fit["execution"].update(max_concurrent=8, poll_interval=5))
    fit_dir.edit_fit(use_rescore_execution({"backend": "slurm", "slurm": {"time": "00:20:00"}}))
    rescore_with = fit_spec.load(fit_dir.fit_path).rescore_with()
    assert rescore_with == fit_spec.Execution(backend="slurm", slurm=fit_spec.SlurmSettings(time="00:20:00"))


@pytest.mark.parametrize(
    "block, message",
    [
        ({"backend": "slurm"}, "rescore_execution.slurm.time is required"),
        ({"backend": "pbs"}, "rescore_execution.backend must be one of"),
        ({"backend": "local", "slurm": {"time": "01:00:00"}}, "rescore_execution.slurm is only allowed"),
        ({"max_concurrent": 0}, "rescore_execution.max_concurrent must be a positive integer"),
        ({"cores": 1}, "rescore_execution: unknown field 'cores'"),
        ({"backend": "slurm", "slurm": {"time": "00:20:00", "mem": 0}}, "rescore_execution.slurm.mem must be"),
        (["slurm"], "rescore_execution must be a mapping"),
    ],
)
def test_rescore_execution_is_validated_with_its_own_name(fit_dir, capsys, block, message):
    fit_dir.edit_fit(use_rescore_execution(block))
    assert main(["validate", str(fit_dir.fit_path)]) != 0
    assert message in capsys.readouterr().err


def test_rescore_execution_leaves_spec_hash_unchanged(fit_dir):
    before = fit_spec.load(fit_dir.fit_path).spec_hash()
    fit_dir.edit_fit(use_rescore_execution(RESCORE_SLURM))
    assert fit_spec.load(fit_dir.fit_path).spec_hash() == before


def test_validate_prints_rescore_sbatch_flags(fit_dir, capsys):
    fit_dir.edit_fit(use_slurm(qos="long"))
    fit_dir.edit_fit(use_rescore_execution(RESCORE_SLURM))
    assert main(["validate", str(fit_dir.fit_path)]) == 0
    out = capsys.readouterr().out
    assert "sbatch flags: -q long -t 04:00:00" in out
    assert "rescore sbatch flags: -t 00:20:00 -c 1" in out


def test_tmp_warning_when_only_rescore_runs_on_slurm(fit_dir):
    fit_dir.edit_fit(use_rescore_execution(RESCORE_SLURM))
    assert any("is under /tmp" in warning for warning in fit_spec.load(fit_dir.fit_path).warnings())
