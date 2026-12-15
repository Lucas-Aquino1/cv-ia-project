"""Testes de integração ponta a ponta da CLI determinística do CV Copilot (Marco 1)."""

from __future__ import annotations

import json
from pathlib import Path

import openpyxl
import pytest
import yaml

import cv_copilot.cli as cli_module
from cv_copilot.cli import main
from cv_copilot.core import JobRepository, JobStatus
from cv_copilot.scraper import JobSnapshot, ScrapeOutcome, parse_job_html

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures" / "jobs"
EXAMPLE_PROFILE = REPO_ROOT / "profiles" / "master_profile.example.yaml"
EXAMPLE_TEMPLATE = REPO_ROOT / "templates" / "cv_template.example.docx"
SYNONYMS_FILE = REPO_ROOT / "config" / "synonyms.yaml"


def _write_temp_config(tmp_path: Path) -> Path:
    """Cria um config.yaml isolado em tmp_path sem tocar em data/ ou applications/ reais."""
    config_path = tmp_path / "config.yaml"
    payload = {
        "language_default": "pt-BR",
        "paths": {
            "database": str(tmp_path / "data" / "tracker.db"),
            "spreadsheet": str(tmp_path / "data" / "vagas.xlsx"),
            "applications_dir": str(tmp_path / "applications"),
            "playwright_profile": str(tmp_path / "data" / "playwright_profile"),
        },
        "profiles": {
            "pt-BR": str(EXAMPLE_PROFILE),
            "en": str(EXAMPLE_PROFILE),
        },
        "templates": {
            "pt-BR": str(EXAMPLE_TEMPLATE),
            "en": str(EXAMPLE_TEMPLATE),
        },
        "pdf": {
            "converter": "auto",
        },
    }
    config_path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
    return config_path


@pytest.mark.integration
def test_cli_init_creates_database_spreadsheet_and_applications_dir(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`cv-copilot init` inicializa tracker.db, vagas.xlsx e diretório applications."""
    cfg_path = _write_temp_config(tmp_path)

    exit_code = main(["init", "--config", str(cfg_path)])

    assert exit_code == 0
    assert (tmp_path / "data" / "tracker.db").is_file()
    assert (tmp_path / "data" / "vagas.xlsx").is_file()
    assert (tmp_path / "applications").is_dir()

    captured = capsys.readouterr()
    assert "tracker.db" in captured.out
    assert "vagas.xlsx" in captured.out


@pytest.mark.integration
def test_cli_add_job_list_jobs_and_sync_sheet_workflow(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Testa add-job (URL mockada + HTML local), list-jobs com filtros e sync-sheet."""
    cfg_path = _write_temp_config(tmp_path)
    greenhouse_html = (FIXTURES_DIR / "greenhouse_jsonld.html").read_text(encoding="utf-8")
    greenhouse_url = "https://boards.greenhouse.io/acmecorp/jobs/123456"

    def _fake_fetch(url: str, *args: object, **kwargs: object) -> JobSnapshot:
        return parse_job_html(greenhouse_html, url=url)

    monkeypatch.setattr(cli_module, "fetch_job_url", _fake_fetch)

    assert main(["init", "--config", str(cfg_path)]) == 0
    capsys.readouterr()

    # 1) add-job via --url (com scraper mockado)
    exit_code = main(["add-job", "--config", str(cfg_path), "--url", greenhouse_url, "--json"])
    assert exit_code == 0
    added = json.loads(capsys.readouterr().out)
    assert added["id"] == "JOB-001"
    assert added["status"] == JobStatus.SALVA.value
    assert added["plataforma"] == "Greenhouse"
    snapshot_path = Path(added["snapshot_path"])
    assert snapshot_path.is_file()
    snapshot_data = json.loads(snapshot_path.read_text(encoding="utf-8"))
    assert "Python" in snapshot_data["description_text"]

    # 2) add-job via --html-file (vaga encerrada e login wall)
    closed_exit = main(
        [
            "add-job",
            "--config",
            str(cfg_path),
            "--url",
            "https://jobs.example.com/closed-1",
            "--html-file",
            str(FIXTURES_DIR / "closed_job.html"),
            "--json",
        ]
    )
    assert closed_exit == 0
    closed_job = json.loads(capsys.readouterr().out)
    assert closed_job["id"] == "JOB-002"
    assert closed_job["status"] == JobStatus.ENCERRADA.value

    login_exit = main(
        [
            "add-job",
            "--config",
            str(cfg_path),
            "--url",
            "https://jobs.example.com/login-1",
            "--html-file",
            str(FIXTURES_DIR / "login_wall.html"),
            "--json",
        ]
    )
    assert login_exit == 0
    login_job = json.loads(capsys.readouterr().out)
    assert login_job["id"] == "JOB-003"
    assert login_job["status"] == JobStatus.REQUER_ACAO_MANUAL.value

    # 3) list-jobs --active-only deve excluir JOB-002 (Encerrada)
    assert main(["list-jobs", "--config", str(cfg_path), "--active-only", "--json"]) == 0
    active_jobs = json.loads(capsys.readouterr().out)
    assert [item["id"] for item in active_jobs] == ["JOB-001", "JOB-003"]

    # 4) Editar planilha manualmente e rodar sync-sheet
    xlsx_path = tmp_path / "data" / "vagas.xlsx"
    wb = openpyxl.load_workbook(xlsx_path)
    ws = wb.active
    assert ws is not None
    headers = [cell.value for cell in ws[1]]
    status_col = headers.index("status") + 1
    obs_col = headers.index("observacoes") + 1
    ws.cell(row=2, column=status_col, value=JobStatus.ENTREVISTA_RH.value)
    ws.cell(row=2, column=obs_col, value="Recrutadora enviou convite")
    wb.save(xlsx_path)
    wb.close()

    assert main(["sync-sheet", "--config", str(cfg_path), "--json"]) == 0
    sync_out = json.loads(capsys.readouterr().out)
    assert sync_out["imported_updates"] >= 1

    repo = JobRepository(tmp_path / "data" / "tracker.db")
    refreshed = repo.get_job("JOB-001")
    assert refreshed is not None
    assert refreshed.status is JobStatus.ENTREVISTA_RH
    assert refreshed.observacoes == "Recrutadora enviou convite"


@pytest.mark.integration
def test_cli_match_ats_render_cv_and_audit_cv_end_to_end(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Fluxo completo: add-job -> match-ats -> render-cv (válido e alucinado) -> audit-cv."""
    cfg_path = _write_temp_config(tmp_path)

    assert main(["init", "--config", str(cfg_path)]) == 0
    capsys.readouterr()

    assert (
        main(
            [
                "add-job",
                "--config",
                str(cfg_path),
                "--url",
                "https://boards.greenhouse.io/acmecorp/jobs/999",
                "--html-file",
                str(FIXTURES_DIR / "greenhouse_jsonld.html"),
            ]
        )
        == 0
    )
    capsys.readouterr()

    # 1) match-ats atualiza score_ats no SQLite e gera ats_report.json
    match_code = main(
        [
            "match-ats",
            "--config",
            str(cfg_path),
            "--job-id",
            "JOB-001",
            "--profile",
            str(EXAMPLE_PROFILE),
            "--synonyms",
            str(SYNONYMS_FILE),
            "--json",
        ]
    )
    assert match_code == 0
    ats_data = json.loads(capsys.readouterr().out)
    assert 0 <= ats_data["score"] <= 100
    assert Path(ats_data["report_path"]).is_file()

    repo = JobRepository(tmp_path / "data" / "tracker.db")
    job_after_ats = repo.get_job("JOB-001")
    assert job_after_ats is not None
    assert job_after_ats.score_ats == float(ats_data["score"])

    # 2) render-cv com patch válido e conversão PDF mockada
    valid_patch_path = tmp_path / "cv_patch_valid.json"
    valid_patch_path.write_text(
        json.dumps(
            {
                "summary": "Engenheiro Backend Python com foco em APIs REST, FastAPI e TDD.",
                "skills": ["Python", "FastAPI", "Docker", "pytest"],
            }
        ),
        encoding="utf-8",
    )

    def _fake_pdf(docx_path: Path, pdf_path: Path | None = None, backend: str = "auto") -> Path:
        target = pdf_path or docx_path.with_suffix(".pdf")
        target.write_bytes(b"%PDF-1.4\n%fake\n")
        return target

    monkeypatch.setattr(cli_module, "convert_docx_to_pdf", _fake_pdf)

    render_code = main(
        [
            "render-cv",
            "--config",
            str(cfg_path),
            "--job-id",
            "JOB-001",
            "--patch",
            str(valid_patch_path),
            "--json",
        ]
    )
    assert render_code == 0
    render_out = json.loads(capsys.readouterr().out)
    rendered_docx = Path(render_out["docx_path"])
    rendered_pdf = Path(render_out["pdf_path"])
    assert rendered_docx.is_file()
    assert rendered_pdf.is_file()

    job_after_render = repo.get_job("JOB-001")
    assert job_after_render is not None
    assert job_after_render.curriculo_versao == str(rendered_pdf)

    # 3) render-cv com patch alucinado deve falhar com código != 0
    bad_patch_path = tmp_path / "cv_patch_bad.json"
    bad_patch_path.write_text(
        json.dumps({"skills": ["Python", "Rust", "COBOL"]}),
        encoding="utf-8",
    )
    bad_code = main(
        [
            "render-cv",
            "--config",
            str(cfg_path),
            "--job-id",
            "JOB-001",
            "--patch",
            str(bad_patch_path),
            "--no-pdf",
        ]
    )
    assert bad_code == 1
    assert "alucinação" in capsys.readouterr().err.lower()

    # 4) audit-cv com --job-id e --resume (alias de --cv)
    audit_code = main(
        [
            "audit-cv",
            "--config",
            str(cfg_path),
            "--job-id",
            "JOB-001",
            "--resume",
            str(rendered_docx),
            "--synonyms",
            str(SYNONYMS_FILE),
            "--json",
        ]
    )
    assert audit_code == 0
    audit_results = json.loads(capsys.readouterr().out)
    assert len(audit_results) == 1
    assert audit_results[0]["resume"] == str(rendered_docx)
    assert 0 <= audit_results[0]["score"] <= 100

    # 5) audit-cv com --url (mockado) e --cv
    monkeypatch.setattr(
        cli_module,
        "fetch_job_url",
        lambda url, *a, **k: JobSnapshot(
            url=url,
            final_url=url,
            outcome=ScrapeOutcome.OK,
            empresa="Acme",
            cargo="Backend Python",
            description_text="Buscamos especialista em Python, FastAPI, Docker e pytest.",
        ),
    )
    audit_url_code = main(
        [
            "audit-cv",
            "--url",
            "https://example.com/vaga/python",
            "--cv",
            str(rendered_docx),
            "--synonyms",
            str(SYNONYMS_FILE),
            "--json",
        ]
    )
    assert audit_url_code == 0
    audit_url_out = json.loads(capsys.readouterr().out)
    assert audit_url_out[0]["score"] > 0
