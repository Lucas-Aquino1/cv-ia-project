"""Sincronização bidirecional determinística entre SQLite e a planilha vagas.xlsx."""

from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from cv_copilot.core.database import JobRepository
from cv_copilot.core.models import JobRecord, JobStatus

SPREADSHEET_COLUMNS: tuple[str, ...] = (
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

MANUAL_FIELDS: tuple[str, ...] = (
    "status",
    "proxima_acao",
    "observacoes",
    "data_candidatura",
)

COLUMN_WIDTHS: dict[str, int] = {
    "id": 12,
    "empresa": 22,
    "cargo": 28,
    "status": 24,
    "plataforma": 16,
    "url": 42,
    "idioma": 10,
    "modelo_trabalho": 18,
    "localidade": 22,
    "data_descoberta": 16,
    "data_candidatura": 16,
    "ultima_atualizacao": 26,
    "ultima_checagem": 26,
    "score_ats": 12,
    "curriculo_versao": 36,
    "ultimo_email_resumo": 32,
    "proxima_acao": 28,
    "observacoes": 42,
}


@dataclass
class SyncReport:
    """Resumo determinístico da execução de `sync_spreadsheet`."""

    exported_count: int = 0
    imported_updates: int = 0
    updated_job_ids: list[str] = field(default_factory=list)
    backup_path: Path | None = None
    xlsx_path: Path | None = None


def _normalize_cell_str(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    return text if text else None


def _import_manual_edits(repo: JobRepository, xlsx_path: Path) -> list[str]:
    """Lê edições manuais de um `.xlsx` existente aplicando regras de conflito."""
    updated_ids: list[str] = []
    wb = openpyxl.load_workbook(xlsx_path, data_only=True)
    try:
        ws = wb.active
        if ws is None or ws.max_row < 2:
            return updated_ids

        headers = [cell.value for cell in ws[1]]
        header_map = {
            str(name).strip(): idx for idx, name in enumerate(headers) if name is not None
        }
        if "id" not in header_map:
            return updated_ids

        now_ts = datetime.now(UTC).replace(microsecond=0).isoformat()
        for row in ws.iter_rows(min_row=2, values_only=True):
            raw_id = row[header_map["id"]] if header_map["id"] < len(row) else None
            job_id = _normalize_cell_str(raw_id)
            if not job_id:
                continue

            existing = repo.get_job(job_id)
            if existing is None:
                continue

            changed = False
            new_status = existing.status
            new_proxima_acao = existing.proxima_acao
            new_observacoes = existing.observacoes
            new_data_candidatura = existing.data_candidatura

            if "status" in header_map and header_map["status"] < len(row):
                raw_status = _normalize_cell_str(row[header_map["status"]])
                if raw_status is not None:
                    candidate_status = JobStatus(raw_status)
                    if candidate_status != existing.status:
                        new_status = candidate_status
                        changed = True

            if "proxima_acao" in header_map and header_map["proxima_acao"] < len(row):
                candidate_action = _normalize_cell_str(row[header_map["proxima_acao"]])
                if candidate_action != existing.proxima_acao:
                    new_proxima_acao = candidate_action
                    changed = True

            if "observacoes" in header_map and header_map["observacoes"] < len(row):
                candidate_notes = _normalize_cell_str(row[header_map["observacoes"]])
                if candidate_notes != existing.observacoes:
                    new_observacoes = candidate_notes
                    changed = True

            if "data_candidatura" in header_map and header_map["data_candidatura"] < len(row):
                candidate_date = _normalize_cell_str(row[header_map["data_candidatura"]])
                if candidate_date != existing.data_candidatura:
                    new_data_candidatura = candidate_date
                    changed = True

            if changed:
                merged = JobRecord(
                    id=existing.id,
                    empresa=existing.empresa,
                    cargo=existing.cargo,
                    status=new_status,
                    plataforma=existing.plataforma,
                    url=existing.url,
                    idioma=existing.idioma,
                    modelo_trabalho=existing.modelo_trabalho,
                    localidade=existing.localidade,
                    data_descoberta=existing.data_descoberta,
                    data_candidatura=new_data_candidatura,
                    ultima_atualizacao=now_ts,
                    ultima_checagem=existing.ultima_checagem,
                    score_ats=existing.score_ats,
                    curriculo_versao=existing.curriculo_versao,
                    ultimo_email_resumo=existing.ultimo_email_resumo,
                    proxima_acao=new_proxima_acao,
                    observacoes=new_observacoes,
                )
                repo.upsert_job(merged)
                updated_ids.append(existing.id)
    finally:
        wb.close()

    return updated_ids


def _export_jobs_to_xlsx(jobs: list[JobRecord], xlsx_path: Path) -> None:
    """Exporta todos os registros do SQLite para `.xlsx` formatado."""
    xlsx_path.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Vagas"

    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
    header_alignment = Alignment(horizontal="left", vertical="center")

    ws.append(list(SPREADSHEET_COLUMNS))
    for col_idx, col_name in enumerate(SPREADSHEET_COLUMNS, start=1):
        cell = ws.cell(row=1, column=col_idx)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_alignment
        col_letter = get_column_letter(col_idx)
        ws.column_dimensions[col_letter].width = COLUMN_WIDTHS.get(col_name, 18)

    for job in jobs:
        row_values = [
            job.id,
            job.empresa,
            job.cargo,
            job.status.value,
            job.plataforma,
            job.url,
            job.idioma,
            job.modelo_trabalho,
            job.localidade,
            job.data_descoberta,
            job.data_candidatura,
            job.ultima_atualizacao,
            job.ultima_checagem,
            job.score_ats,
            job.curriculo_versao,
            job.ultimo_email_resumo,
            job.proxima_acao,
            job.observacoes,
        ]
        ws.append(row_values)

    ws.freeze_panes = "A2"
    last_col = get_column_letter(len(SPREADSHEET_COLUMNS))
    ws.auto_filter.ref = f"A1:{last_col}{max(1, ws.max_row)}"

    try:
        wb.save(xlsx_path)
    finally:
        wb.close()


def sync_spreadsheet(repo: JobRepository, xlsx_path: Path) -> SyncReport:
    """Sincroniza SQLite <-> `.xlsx` aplicando regras determinísticas de conflito e backup."""
    target_path = Path(xlsx_path)
    backup_path: Path | None = None
    updated_ids: list[str] = []

    if target_path.exists():
        backup_path = target_path.with_name(f"{target_path.name}.bak")
        shutil.copy2(target_path, backup_path)
        updated_ids = _import_manual_edits(repo, target_path)

    jobs = repo.list_jobs()
    _export_jobs_to_xlsx(jobs, target_path)

    return SyncReport(
        exported_count=len(jobs),
        imported_updates=len(updated_ids),
        updated_job_ids=updated_ids,
        backup_path=backup_path,
        xlsx_path=target_path,
    )
