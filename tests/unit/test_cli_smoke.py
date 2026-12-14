"""Testes iniciais (smoke/TDD) da CLI do CV Copilot."""

from __future__ import annotations

import pytest

from cv_copilot import __version__
from cv_copilot.cli import check_environment, main


@pytest.mark.unit
def test_version_flag_outputs_package_version(capsys: pytest.CaptureFixture[str]) -> None:
    """Garante que `--version` imprime a versão do pacote e encerra com código 0."""
    with pytest.raises(SystemExit) as exc_info:
        main(["--version"])

    assert exc_info.value.code == 0
    captured = capsys.readouterr()
    assert __version__ in captured.out


@pytest.mark.unit
def test_doctor_command_reports_environment_fields(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Garante que `doctor` imprime o diagnóstico de ambiente esperado."""
    exit_code = main(["doctor"])

    assert exit_code == 0
    captured = capsys.readouterr()
    assert f"version: {__version__}" in captured.out
    assert "python:" in captured.out
    assert "git_available:" in captured.out


@pytest.mark.unit
def test_check_environment_returns_expected_keys() -> None:
    """Valida as chaves retornadas por `check_environment`."""
    env = check_environment()

    assert set(env.keys()) == {
        "version",
        "python",
        "git_available",
        "soffice_available",
        "word_available",
    }
