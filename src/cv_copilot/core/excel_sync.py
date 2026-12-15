"""Sincronização bidirecional determinística entre SQLite e a planilha vagas.xlsx."""

from __future__ import annotations

import shutil
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from cv_copilot.core.database import JobRepository
from cv_copilot.core.models import JOB_COLUMNS, JobRecord, JobStatus, utc_now_iso

SPREADSHEET_COLUMNS: tuple[str, ...] = JOB_COLUMNS

MANUAL_TEXT_FIELDS: tuple[str, ...] = (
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


def _read_cell(row: tuple[Any, ...], header_map: dict[str, int], column: str) -> tuple[bool, Any]:
    idx = header_map.get(column)
    if idx is None or idx >= len(row):
        return False, None
    return True, row[idx]


def _extract_manual_updates(
    existing: JobRecord, row: tuple[Any, ...], header_map: dict[str, int]
) -> dict[str, Any]:
    """Identifica alterações feitas manualmente nos campos editáveis da planilha."""
    updates: dict[str, Any] = {}

    has_status, raw_status_val = _read_cell(row, header_map, "status")
    if has_status:
        raw_status = _normalize_cell_str(raw_status_val)
        if raw_status is not None:
            candidate_status = JobStatus(raw_status)
            if candidate_status != existing.status:
                updates["status"] = candidate_status

    for field_name in MANUAL_TEXT_FIELDS:
        has_field, raw_val = _read_cell(row, header_map, field_name)
        if not has_field:
            continue
        candidate_val = _normalize_cell_str(raw_val)
        if candidate_val != getattr(existing, field_name):
            updates[field_name] = candidate_val

    return updates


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

        now_ts = utc_now_iso()
        for row in ws.iter_rows(min_row=2, values_only=True):
            _, raw_id = _read_cell(row, header_map, "id")
            job_id = _normalize_cell_str(raw_id)
            if not job_id:
                continue

            existing = repo.get_job(job_id)
            if existing is None:
                continue

            updates = _extract_manual_updates(existing, row, header_map)
            if updates:
                merged = replace(existing, ultima_atualizacao=now_ts, **updates)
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
        ws.append(job.to_row_values())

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
