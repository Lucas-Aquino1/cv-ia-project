"""Validador local de Conventional Commits para o hook commit-msg."""

from __future__ import annotations

import re
import sys
from pathlib import Path

PATTERN = re.compile(
    r"^(feat|fix|test|refactor|docs|ci|chore|build|perf|style)(\([a-z0-9._-]+\))?!?: .+"
)


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("Uso: check_conventional_commit.py <commit_msg_file>", file=sys.stderr)
        return 2

    msg_path = Path(argv[1])
    first_line = msg_path.read_text(encoding="utf-8").splitlines()[0].strip()

    if first_line.startswith(("Merge ", "Revert ")):
        return 0

    if not PATTERN.match(first_line):
        print(
            "Erro: mensagem de commit fora do padrão Conventional Commits.\n"
            "Exemplo válido: 'feat(cli): add doctor command' ou 'test: cover ats matcher'\n"
            "Tipos aceitos: feat, fix, test, refactor, docs, ci, chore, build, perf, style",
            file=sys.stderr,
        )
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
