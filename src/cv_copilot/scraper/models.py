"""Modelos de dados do extrator determinístico de vagas."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class ScrapeOutcome(StrEnum):
    """Resultado determinístico da coleta/extração de uma página de vaga."""

    OK = "ok"
    CLOSED = "closed"
    NEEDS_BROWSER = "needs_browser"
    MANUAL_ACTION_REQUIRED = "manual_action_required"
    ERROR = "error"


@dataclass(slots=True)
class JobSnapshot:
    """Snapshot estruturado extraído de uma página de vaga (0 tokens)."""

    url: str
    final_url: str
    outcome: ScrapeOutcome
    empresa: str = ""
    cargo: str = ""
    plataforma: str = ""
    idioma: str = ""
    modelo_trabalho: str = ""
    localidade: str = ""
    description_text: str = ""
    extraction_method: str = "none"
    raw_metadata: dict[str, Any] = field(default_factory=dict)
