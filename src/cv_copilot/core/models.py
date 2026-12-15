"""Modelos de domínio e utilitários determinísticos do núcleo do CV Copilot."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

TRACKING_QUERY_PARAMS: frozenset[str] = frozenset({"fbclid", "gclid"})

JOB_COLUMNS: tuple[str, ...] = (
    "id",
    "empresa",
    "cargo",
    "status",
    "plataforma",
    "url",
    "idioma",
    "modelo_trabalho",
    "localidade",
    "data_descoberta",
    "data_candidatura",
    "ultima_atualizacao",
    "ultima_checagem",
    "score_ats",
    "curriculo_versao",
    "ultimo_email_resumo",
    "proxima_acao",
    "observacoes",
)


class JobStatus(StrEnum):
    """Status padronizados do pipeline de candidaturas."""

    SALVA = "Salva"
    CANDIDATURA_ENVIADA = "Candidatura Enviada"
    EM_ANALISE = "Em Análise"
    TESTE_CASE = "Teste/Case"
    ENTREVISTA_RH = "Entrevista RH"
    ENTREVISTA_TECNICA = "Entrevista Técnica"
    PROPOSTA = "Proposta"
    REJEITADA = "Rejeitada"
    ENCERRADA = "Encerrada"
    SEM_RESPOSTA = "Sem Resposta (Ghosting)"
    REQUER_ACAO_MANUAL = "Requer Ação Manual"


INACTIVE_STATUSES: frozenset[JobStatus] = frozenset(
    {
        JobStatus.REJEITADA,
        JobStatus.ENCERRADA,
        JobStatus.SEM_RESPOSTA,
    }
)


def utc_now_iso() -> str:
    """Retorna timestamp ISO 8601 em UTC com precisão de segundos."""
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def utc_today_iso() -> str:
    """Retorna data atual em UTC no formato YYYY-MM-DD."""
    return datetime.now(UTC).date().isoformat()


def normalize_url(url: str) -> str:
    """Normaliza uma URL removendo parâmetros de rastreio, fragmento e barra final."""
    cleaned = url.strip()
    if not cleaned:
        return ""

    parts = urlsplit(cleaned)
    scheme = parts.scheme.lower()
    netloc = parts.netloc.lower()
    path = parts.path.rstrip("/")

    filtered_query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in TRACKING_QUERY_PARAMS
    ]
    query = urlencode(filtered_query, doseq=True)

    return urlunsplit((scheme, netloc, path, query, ""))


@dataclass
class JobRecord:
    """Representa uma vaga acompanhada no SQLite e na planilha vagas.xlsx."""

    id: str = ""
    empresa: str = ""
    cargo: str = ""
    status: JobStatus = JobStatus.SALVA
    plataforma: str = ""
    url: str = ""
    idioma: str = "pt-BR"
    modelo_trabalho: str = ""
    localidade: str = ""
    data_descoberta: str | None = None
    data_candidatura: str | None = None
    ultima_atualizacao: str | None = None
    ultima_checagem: str | None = None
    score_ats: float | None = None
    curriculo_versao: str | None = None
    ultimo_email_resumo: str | None = None
    proxima_acao: str | None = None
    observacoes: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.status, JobStatus):
            self.status = JobStatus(self.status)
        if self.score_ats is not None:
            self.score_ats = float(self.score_ats)

    def to_row_values(self) -> list[Any]:
        """Serializa os campos do registro na ordem exata de `JOB_COLUMNS`."""
        values: list[Any] = []
        for column in JOB_COLUMNS:
            raw_value = getattr(self, column)
            values.append(raw_value.value if isinstance(raw_value, JobStatus) else raw_value)
        return values
