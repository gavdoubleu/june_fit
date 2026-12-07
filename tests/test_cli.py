"""End-to-end behaviour of the june-fit CLI."""

from june_fit.cli import main


def test_validate_accepts_good_fit(fit_dir, capsys):
    assert main(["validate", str(fit_dir.fit_path)]) == 0
    assert "ok" in capsys.readouterr().out.lower()
