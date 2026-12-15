"""Repositório SQLite transacional para acompanhamento de candidaturas."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from cv_copilot.core.models import INACTIVE_STATUSES, JobRecord, JobStatus, normalize_url

_JOB_ID_PATTERN = re.compile(r"^JOB-(\d+)$")

_CREATE_JOBS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    empresa TEXT NOT NULL DEFAULT '',
    cargo TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Salva',
    plataforma TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    normalized_url TEXT,
    idioma TEXT NOT NULL DEFAULT 'pt-BR',
    modelo_trabalho TEXT NOT NULL DEFAULT '',
    localidade TEXT NOT NULL DEFAULT '',
    data_descoberta TEXT,
    data_candidatura TEXT,
    ultima_atualizacao TEXT,
    ultima_checagem TEXT,
    score_ats REAL,
    curriculo_versao TEXT,
    ultimo_email_resumo TEXT,
    proxima_acao TEXT,
    observacoes TEXT
);
"""

_CREATE_URL_INDEX_SQL = """
CREATE UNIQUE INDEX IF NOT EXISTS idx_jobs_normalized_url
ON jobs (normalized_url)
WHERE normalized_url IS NOT NULL AND normalized_url != '';
"""


def _now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def _today_iso() -> str:
    return datetime.now(UTC).date().isoformat()


class JobRepository:
    """Camada de persistência SQLite para registros de vagas (`JobRecord`)."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def init_schema(self) -> None:
        """Cria tabela `jobs` e índice único de URL normalizada se não existirem."""
        with self._connection() as conn:
            conn.execute(_CREATE_JOBS_TABLE_SQL)
            conn.execute(_CREATE_URL_INDEX_SQL)

    def _next_job_id(self, conn: sqlite3.Connection) -> str:
        rows = conn.execute("SELECT id FROM jobs WHERE id LIKE 'JOB-%'").fetchall()
        max_num = 0
        for row in rows:
            match = _JOB_ID_PATTERN.match(str(row["id"]))
            if match:
                max_num = max(max_num, int(match.group(1)))
        return f"JOB-{max_num + 1:03d}"

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> JobRecord:
        return JobRecord(
            id=row["id"],
            empresa=row["empresa"],
            cargo=row["cargo"],
            status=JobStatus(row["status"]),
            plataforma=row["plataforma"],
            url=row["url"],
            idioma=row["idioma"],
            modelo_trabalho=row["modelo_trabalho"],
            localidade=row["localidade"],
            data_descoberta=row["data_descoberta"],
            data_candidatura=row["data_candidatura"],
            ultima_atualizacao=row["ultima_atualizacao"],
            ultima_checagem=row["ultima_checagem"],
            score_ats=row["score_ats"],
            curriculo_versao=row["curriculo_versao"],
            ultimo_email_resumo=row["ultimo_email_resumo"],
            proxima_acao=row["proxima_acao"],
            observacoes=row["observacoes"],
        )

    @staticmethod
    def _merge_deduplicated(
        existing: JobRecord, incoming: JobRecord, canonical_url: str, now_ts: str
    ) -> JobRecord:
        """Mescla dados de reimportação/deduplicação preservando metadados já coletados."""
        status = (
            existing.status
            if incoming.status is JobStatus.SALVA and existing.status is not JobStatus.SALVA
            else incoming.status
        )
        return JobRecord(
            id=existing.id,
            empresa=incoming.empresa or existing.empresa,
            cargo=incoming.cargo or existing.cargo,
            status=status,
            plataforma=incoming.plataforma or existing.plataforma,
            url=canonical_url or existing.url,
            idioma=incoming.idioma or existing.idioma,
            modelo_trabalho=incoming.modelo_trabalho or existing.modelo_trabalho,
            localidade=incoming.localidade or existing.localidade,
            data_descoberta=incoming.data_descoberta or existing.data_descoberta,
            data_candidatura=(
                incoming.data_candidatura
                if incoming.data_candidatura is not None
                else existing.data_candidatura
            ),
            ultima_atualizacao=now_ts,
            ultima_checagem=(
                incoming.ultima_checagem
                if incoming.ultima_checagem is not None
                else existing.ultima_checagem
            ),
            score_ats=(
                incoming.score_ats if incoming.score_ats is not None else existing.score_ats
            ),
            curriculo_versao=(
                incoming.curriculo_versao
                if incoming.curriculo_versao is not None
                else existing.curriculo_versao
            ),
            ultimo_email_resumo=(
                incoming.ultimo_email_resumo
                if incoming.ultimo_email_resumo is not None
                else existing.ultimo_email_resumo
            ),
            proxima_acao=(
                incoming.proxima_acao
                if incoming.proxima_acao is not None
                else existing.proxima_acao
            ),
            observacoes=(
                incoming.observacoes if incoming.observacoes is not None else existing.observacoes
            ),
        )

    def upsert_job(self, job: JobRecord) -> JobRecord:
        """Insere nova vaga ou atualiza existente por `id` ou URL normalizada."""
        now_ts = _now_iso()
        norm_url = normalize_url(job.url) if job.url else ""
        canonical_url = norm_url or job.url.strip()

        with self._connection() as conn:
            existing_row: sqlite3.Row | None = None
            matched_by_id = False

            if job.id:
                existing_row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job.id,)).fetchone()
                matched_by_id = existing_row is not None

            if existing_row is None and norm_url:
                existing_row = conn.execute(
                    "SELECT * FROM jobs WHERE normalized_url = ?", (norm_url,)
                ).fetchone()

            if existing_row is not None:
                existing = self._row_to_record(existing_row)
                if matched_by_id:
                    record = JobRecord(
                        id=existing.id,
                        empresa=job.empresa,
                        cargo=job.cargo,
                        status=job.status,
                        plataforma=job.plataforma,
                        url=canonical_url,
                        idioma=job.idioma,
                        modelo_trabalho=job.modelo_trabalho,
                        localidade=job.localidade,
                        data_descoberta=job.data_descoberta or existing.data_descoberta,
                        data_candidatura=job.data_candidatura,
                        ultima_atualizacao=job.ultima_atualizacao or now_ts,
                        ultima_checagem=job.ultima_checagem,
                        score_ats=job.score_ats,
                        curriculo_versao=job.curriculo_versao,
                        ultimo_email_resumo=job.ultimo_email_resumo,
                        proxima_acao=job.proxima_acao,
                        observacoes=job.observacoes,
                    )
                else:
                    record = self._merge_deduplicated(existing, job, canonical_url, now_ts)

                conn.execute(
                    """
                    UPDATE jobs
                    SET empresa = ?, cargo = ?, status = ?, plataforma = ?, url = ?,
                        normalized_url = ?, idioma = ?, modelo_trabalho = ?, localidade = ?,
                        data_descoberta = ?, data_candidatura = ?, ultima_atualizacao = ?,
                        ultima_checagem = ?, score_ats = ?, curriculo_versao = ?,
                        ultimo_email_resumo = ?, proxima_acao = ?, observacoes = ?
                    WHERE id = ?
                    """,
                    (
                        record.empresa,
                        record.cargo,
                        record.status.value,
                        record.plataforma,
                        record.url,
                        norm_url or None,
                        record.idioma,
                        record.modelo_trabalho,
                        record.localidade,
                        record.data_descoberta,
                        record.data_candidatura,
                        record.ultima_atualizacao,
                        record.ultima_checagem,
                        record.score_ats,
                        record.curriculo_versao,
                        record.ultimo_email_resumo,
                        record.proxima_acao,
                        record.observacoes,
                        record.id,
                    ),
                )
                return record

            new_id = job.id or self._next_job_id(conn)
            record = JobRecord(
                id=new_id,
                empresa=job.empresa,
                cargo=job.cargo,
                status=job.status,
                plataforma=job.plataforma,
                url=canonical_url,
                idioma=job.idioma,
                modelo_trabalho=job.modelo_trabalho,
                localidade=job.localidade,
                data_descoberta=job.data_descoberta or _today_iso(),
                data_candidatura=job.data_candidatura,
                ultima_atualizacao=job.ultima_atualizacao or now_ts,
                ultima_checagem=job.ultima_checagem,
                score_ats=job.score_ats,
                curriculo_versao=job.curriculo_versao,
                ultimo_email_resumo=job.ultimo_email_resumo,
                proxima_acao=job.proxima_acao,
                observacoes=job.observacoes,
            )
            conn.execute(
                """
                INSERT INTO jobs (
                    id, empresa, cargo, status, plataforma, url, normalized_url,
                    idioma, modelo_trabalho, localidade, data_descoberta, data_candidatura,
                    ultima_atualizacao, ultima_checagem, score_ats, curriculo_versao,
                    ultimo_email_resumo, proxima_acao, observacoes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.id,
                    record.empresa,
                    record.cargo,
                    record.status.value,
                    record.plataforma,
                    record.url,
                    norm_url or None,
                    record.idioma,
                    record.modelo_trabalho,
                    record.localidade,
                    record.data_descoberta,
                    record.data_candidatura,
                    record.ultima_atualizacao,
                    record.ultima_checagem,
                    record.score_ats,
                    record.curriculo_versao,
                    record.ultimo_email_resumo,
                    record.proxima_acao,
                    record.observacoes,
                ),
            )
            return record

    def get_job(self, job_id: str) -> JobRecord | None:
        """Retorna a vaga pelo ID ou None caso não exista."""
        with self._connection() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return self._row_to_record(row) if row is not None else None

    def list_jobs(
        self, status: JobStatus | None = None, active_only: bool = False
    ) -> list[JobRecord]:
        """Lista vagas ordenadas por ID com filtros opcionais de status e atividade."""
        clauses: list[str] = []
        params: list[str] = []

        if status is not None:
            resolved_status = JobStatus(status)
            clauses.append("status = ?")
            params.append(resolved_status.value)

        if active_only:
            placeholders = ", ".join("?" for _ in INACTIVE_STATUSES)
            clauses.append(f"status NOT IN ({placeholders})")
            params.extend(item.value for item in sorted(INACTIVE_STATUSES, key=lambda s: s.value))

        query = "SELECT * FROM jobs"
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY id ASC"

        with self._connection() as conn:
            rows = conn.execute(query, params).fetchall()
            return [self._row_to_record(row) for row in rows]

    def update_status(self, job_id: str, status: JobStatus, note: str | None = None) -> JobRecord:
        """Atualiza o status (e opcionalmente acrescenta nota) de uma vaga existente."""
        resolved_status = JobStatus(status)
        now_ts = _now_iso()

        with self._connection() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if row is None:
                raise KeyError(f"Vaga não encontrada: {job_id}")

            existing = self._row_to_record(row)
            observacoes = existing.observacoes
            if note is not None and note.strip():
                clean_note = note.strip()
                if observacoes and observacoes.strip():
                    if clean_note not in observacoes:
                        observacoes = f"{observacoes}\n{clean_note}"
                else:
                    observacoes = clean_note

            conn.execute(
                """
                UPDATE jobs
                SET status = ?, ultima_atualizacao = ?, observacoes = ?
                WHERE id = ?
                """,
                (resolved_status.value, now_ts, observacoes, job_id),
            )
            updated_row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            assert updated_row is not None
            return self._row_to_record(updated_row)
