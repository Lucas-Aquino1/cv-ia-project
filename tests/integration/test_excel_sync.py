"""Testes de integração para sincronização bidirecional SQLite <-> vagas.xlsx."""

from __future__ import annotations

from pathlib import Path

import openpyxl
import pytest

from cv_copilot.core import JobRecord, JobRepository, JobStatus, SyncReport, sync_spreadsheet

EXPECTED_COLUMNS = [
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
]


@pytest.mark.integration
def test_sync_empty_database_creates_formatted_xlsx_with_exact_columns(tmp_path: Path) -> None:
    """Exportar banco vazio cria planilha com as 18 colunas exatas e cabeçalho congelado."""
    repo = JobRepository(tmp_path / "tracker.db")
    repo.init_schema()
    xlsx_path = tmp_path / "vagas.xlsx"

    report = sync_spreadsheet(repo, xlsx_path)

    assert isinstance(report, SyncReport)
    assert report.exported_count == 0
    assert report.imported_updates == 0
    assert report.updated_job_ids == []
    assert report.backup_path is None
    assert xlsx_path.exists()

    wb = openpyxl.load_workbook(xlsx_path)
    try:
        ws = wb.active
        assert ws is not None
        headers = [cell.value for cell in ws[1]]
        assert headers == EXPECTED_COLUMNS
        assert ws.freeze_panes == "A2"
        assert ws.max_row == 1
        assert ws.column_dimensions["A"].width is not None
        assert ws.column_dimensions["A"].width > 0
    finally:
        wb.close()


@pytest.mark.integration
def test_sync_populated_database_exports_all_fields(tmp_path: Path) -> None:
    """Exportar banco populado grava todos os 18 campos corretamente na planilha."""
    repo = JobRepository(tmp_path / "tracker.db")
    repo.init_schema()
    job = repo.upsert_job(
        JobRecord(
            empresa="Acme Tech",
            cargo="Staff Backend Engineer",
            status=JobStatus.CANDIDATURA_ENVIADA,
            plataforma="Greenhouse",
            url="https://boards.greenhouse.io/acme/jobs/100",
            idioma="en",
            modelo_trabalho="Remoto",
            localidade="USA / Remote",
            data_candidatura="2026-12-10",
            ultima_checagem="2026-12-14T10:00:00+00:00",
            score_ats=88.5,
            curriculo_versao="applications/JOB-001/cv.pdf",
            ultimo_email_resumo="Confirmation received",
            proxima_acao="Aguardar retorno",
            observacoes="Boa aderência técnica",
        )
    )
    xlsx_path = tmp_path / "vagas.xlsx"

    report = sync_spreadsheet(repo, xlsx_path)

    assert report.exported_count == 1
    assert report.imported_updates == 0

    wb = openpyxl.load_workbook(xlsx_path)
    try:
        ws = wb.active
        assert ws is not None
        row_values = [cell.value for cell in ws[2]]
        row_map = dict(zip(EXPECTED_COLUMNS, row_values, strict=True))
        assert row_map["id"] == job.id
        assert row_map["empresa"] == "Acme Tech"
        assert row_map["status"] == "Candidatura Enviada"
        assert row_map["score_ats"] == 88.5
        assert row_map["curriculo_versao"] == "applications/JOB-001/cv.pdf"
        assert row_map["proxima_acao"] == "Aguardar retorno"
        assert row_map["observacoes"] == "Boa aderência técnica"
    finally:
        wb.close()


@pytest.mark.integration
def test_sync_imports_manual_edits_and_creates_backup(tmp_path: Path) -> None:
    """Edições manuais em status, observações, próxima ação e data atualizam o SQLite."""
    repo = JobRepository(tmp_path / "tracker.db")
    repo.init_schema()
    repo.upsert_job(
        JobRecord(
            empresa="Nova Labs",
            cargo="Python Engineer",
            status=JobStatus.SALVA,
            url="https://novalabs.example.com/jobs/1",
            observacoes="Nota inicial",
        )
    )
    xlsx_path = tmp_path / "vagas.xlsx"
    sync_spreadsheet(repo, xlsx_path)

    wb = openpyxl.load_workbook(xlsx_path)
    try:
        ws = wb.active
        assert ws is not None
        col_index = {cell.value: idx for idx, cell in enumerate(ws[1], start=1)}
        ws.cell(row=2, column=col_index["status"], value="Entrevista RH")
        ws.cell(row=2, column=col_index["data_candidatura"], value="2026-12-12")
        ws.cell(row=2, column=col_index["proxima_acao"], value="Preparar perguntas")
        ws.cell(row=2, column=col_index["observacoes"], value="Recrutadora chamou no LinkedIn")
        wb.save(xlsx_path)
    finally:
        wb.close()

    report = sync_spreadsheet(repo, xlsx_path)

    assert report.imported_updates == 1
    assert report.updated_job_ids == ["JOB-001"]
    assert report.exported_count == 1
    assert report.backup_path is not None
    assert report.backup_path.exists()
    assert report.backup_path.suffix == ".bak"

    updated = repo.get_job("JOB-001")
    assert updated is not None
    assert updated.status is JobStatus.ENTREVISTA_RH
    assert updated.data_candidatura == "2026-12-12"
    assert updated.proxima_acao == "Preparar perguntas"
    assert updated.observacoes == "Recrutadora chamou no LinkedIn"


@pytest.mark.integration
def test_sync_preserves_automatic_sqlite_fields_over_xlsx_edits(tmp_path: Path) -> None:
    """Alterar score_ats, ultima_checagem ou curriculo_versao no Excel não sobrescreve o SQLite."""
    repo = JobRepository(tmp_path / "tracker.db")
    repo.init_schema()
    repo.upsert_job(
        JobRecord(
            empresa="DataFlow",
            cargo="Analytics Engineer",
            status=JobStatus.EM_ANALISE,
            url="https://dataflow.example.com/jobs/55",
            ultima_checagem="2026-12-14T08:30:00+00:00",
            score_ats=79.0,
            curriculo_versao="applications/JOB-001/cv_v1.pdf",
        )
    )
    xlsx_path = tmp_path / "vagas.xlsx"
    sync_spreadsheet(repo, xlsx_path)

    wb = openpyxl.load_workbook(xlsx_path)
    try:
        ws = wb.active
        assert ws is not None
        col_index = {cell.value: idx for idx, cell in enumerate(ws[1], start=1)}
        ws.cell(row=2, column=col_index["score_ats"], value=99.9)
        ws.cell(row=2, column=col_index["ultima_checagem"], value="2099-01-01T00:00:00+00:00")
        ws.cell(row=2, column=col_index["curriculo_versao"], value="fake_manual.pdf")
        ws.cell(row=2, column=col_index["observacoes"], value="Editado manualmente")
        wb.save(xlsx_path)
    finally:
        wb.close()

    report = sync_spreadsheet(repo, xlsx_path)

    assert report.imported_updates == 1
    persisted = repo.get_job("JOB-001")
    assert persisted is not None
    assert persisted.score_ats == 79.0
    assert persisted.ultima_checagem == "2026-12-14T08:30:00+00:00"
    assert persisted.curriculo_versao == "applications/JOB-001/cv_v1.pdf"
    assert persisted.observacoes == "Editado manualmente"

    wb_after = openpyxl.load_workbook(xlsx_path)
    try:
        ws_after = wb_after.active
        assert ws_after is not None
        col_index = {cell.value: idx for idx, cell in enumerate(ws_after[1], start=1)}
        assert ws_after.cell(row=2, column=col_index["score_ats"]).value == 79.0
        assert (
            ws_after.cell(row=2, column=col_index["ultima_checagem"]).value
            == "2026-12-14T08:30:00+00:00"
        )
        assert (
            ws_after.cell(row=2, column=col_index["curriculo_versao"]).value
            == "applications/JOB-001/cv_v1.pdf"
        )
    finally:
        wb_after.close()
