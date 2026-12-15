"""Modelos de dados, checkpoint e protocolo de clientes para sincronização de e-mails."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Protocol, runtime_checkable

from cv_copilot.core.models import JobStatus


@dataclass
class EmailMessage:
    """Representa uma mensagem de e-mail normalizada para classificação."""

    message_id: str
    uid: str | None
    sender: str
    subject: str
    date: str
    snippet: str
    body: str
    raw_headers: dict[str, str] = field(default_factory=dict)


class EmailClassification(StrEnum):
    """Classificação determinística do impacto de um e-mail no funil de vagas."""

    ENTREVISTA_RH = "entrevista_rh"
    ENTREVISTA_TECNICA = "entrevista_tecnica"
    TESTE_CASE = "teste_case"
    PROPOSTA = "proposta"
    REJEITADA = "rejeitada"
    EM_ANALISE = "em_analise"
    AMBIGUOUS = "ambiguous"
    IGNORED = "ignored"


@dataclass
class EmailMatchResult:
    """Resultado da classificação determinística e vínculo opcional com uma vaga aberta."""

    message: EmailMessage
    classification: EmailClassification
    suggested_status: JobStatus | None
    matched_job_id: str | None
    matched_company: str | None
    confidence: str
    reason: str
    needs_ai: bool


@dataclass
class SyncCheckpoint:
    """Checkpoint persistente para evitar reprocessamento de e-mails já lidos."""

    last_uid: str | None = None
    last_history_id: str | None = None
    updated_at: str | None = None


def load_checkpoint(path: Path) -> SyncCheckpoint:
    """Carrega o checkpoint de sincronização em JSON ou retorna um checkpoint vazio."""
    if not path.exists():
        return SyncCheckpoint()

    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return SyncCheckpoint()

    last_uid = raw.get("last_uid")
    last_history_id = raw.get("last_history_id")
    updated_at = raw.get("updated_at")

    return SyncCheckpoint(
        last_uid=str(last_uid) if last_uid is not None else None,
        last_history_id=str(last_history_id) if last_history_id is not None else None,
        updated_at=str(updated_at) if updated_at is not None else None,
    )


def save_checkpoint(path: Path, checkpoint: SyncCheckpoint) -> None:
    """Persiste o checkpoint de sincronização em formato JSON UTF-8."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "last_uid": checkpoint.last_uid,
        "last_history_id": checkpoint.last_history_id,
        "updated_at": checkpoint.updated_at,
    }
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


@runtime_checkable
class EmailClient(Protocol):
    """Interface comum para adaptadores de leitura incremental de e-mails."""

    def fetch_new_messages(
        self,
        checkpoint: SyncCheckpoint,
        limit: int = 50,
    ) -> tuple[list[EmailMessage], SyncCheckpoint]:
        """Busca mensagens posteriores ao checkpoint e retorna o novo checkpoint."""
        ...
