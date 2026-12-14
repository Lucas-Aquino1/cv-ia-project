"""Interface de linha de comando (CLI) determinística do CV Copilot."""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from cv_copilot import __version__


def check_environment() -> dict[str, object]:
    """Coleta informações diagnósticas básicas do ambiente local."""
    word_path = Path(r"C:\Program Files\Microsoft Office\root\Office16\WINWORD.EXE")
    return {
        "version": __version__,
        "python": sys.version.split()[0],
        "git_available": shutil.which("git") is not None,
        "soffice_available": shutil.which("soffice") is not None,
        "word_available": word_path.exists(),
    }


def build_parser() -> argparse.ArgumentParser:
    """Constrói o parser principal da CLI."""
    parser = argparse.ArgumentParser(
        prog="cv-copilot",
        description="Copilot determinístico para gestão de vagas e adaptação de currículos.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    subparsers = parser.add_subparsers(dest="command")
    subparsers.add_parser("doctor", help="Verifica dependências locais do ambiente.")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Ponto de entrada da CLI."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "doctor":
        info = check_environment()
        for key, value in info.items():
            print(f"{key}: {value}")
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
