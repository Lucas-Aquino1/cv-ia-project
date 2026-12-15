"""Testes de integração dos comandos do Marco 3 (tailor-cv, sync-email, check-daily)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

import cv_copilot.cli as cli_module
from cv_copilot.cli import main
from cv_copilot.core import JobRecord, JobRepository, JobStatus
from cv_copilot.email_sync import EmailMessage, SyncCheckpoint
from cv_copilot.scraper import JobSnapshot, ScrapeOutcome

REPO_ROOT = Path(__file__).resolve().parents[2]
JOB_FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures" / "jobs"
EMAIL_FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures" / "emails"
EXAMPLE_PROFILE = REPO_ROOT / "profiles" / "master_profile.example.yaml"
EXAMPLE_TEMPLATE = REPO_ROOT / "templates" / "cv_template.example.docx"
SYNONYMS_FILE = REPO_ROOT / "config" / "synonyms.yaml"


def _write_temp_config(tmp_path: Path) -> Path:
    """Cria config.yaml isolado em tmp_path sem tocar em data/ ou applications/ reais."""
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
        "pdf": {"converter": "auto"},
        "ai": {
            "provider": "gemini",
            "model": "gemini-3.8-flash",
            "require_confirmation": True,
        },
    }
    config_path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
    return config_path


class _FakeLLMProvider:
    """Provedor fake offline (0 tokens) que devolve respostas em fila."""

    def __init__(self, responses: list[str]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        json_schema: dict[str, Any] | None = None,
    ) -> str:
        self.calls.append(
            {
                "system_prompt": system_prompt,
                "user_prompt": user_prompt,
                "json_schema": json_schema,
            }
        )
        return self._responses.pop(0)


class _FakeEmailClient:
    """Cliente de e-mail fake offline que retorna fixtures e atualiza checkpoint."""

    def __init__(self, messages: list[EmailMessage], next_checkpoint: SyncCheckpoint) -> None:
        self._messages = messages
        self._next_checkpoint = next_checkpoint

    def fetch_new_messages(
        self, checkpoint: SyncCheckpoint, limit: int = 50
    ) -> tuple[list[EmailMessage], SyncCheckpoint]:
        return self._messages[:limit], self._next_checkpoint


def _load_email_fixture(filename: str) -> EmailMessage:
    data = json.loads((EMAIL_FIXTURES_DIR / filename).read_text(encoding="utf-8"))
    return EmailMessage(**data)


@pytest.mark.integration
def test_cli_tailor_cv_review_mode_auto_mode_and_hallucination_guard(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Testa tailor-cv (revisão sem render, --auto com render/PDF e bloqueio anti-alucinação)."""
    cfg_path = _write_temp_config(tmp_path)
    assert main(["init", "--config", str(cfg_path)]) == 0
    assert (
        main(
            [
                "add-job",
                "--config",
                str(cfg_path),
                "--url",
                "https://boards.greenhouse.io/acmecorp/jobs/501",
                "--html-file",
                str(JOB_FIXTURES_DIR / "greenhouse_jsonld.html"),
            ]
        )
        == 0
    )
    capsys.readouterr()

    valid_patch_json = json.dumps(
        {
            "headline": "Desenvolvedor(a) Backend Python & APIs REST",
            "summary": "Especialista em Python, FastAPI, Docker e TDD com foco em APIs REST.",
            "skills": {"languages": ["Python", "SQL"], "frameworks_tools": ["FastAPI", "Docker"]},
        }
    )

    # 1) Modo revisão (sem --auto): salva cv_patch.json sem renderizar .docx/.pdf
    monkeypatch.setattr(
        cli_module, "_create_ai_provider", lambda model: _FakeLLMProvider([valid_patch_json])
    )
    code_review = main(
        [
            "tailor-cv",
            "--config",
            str(cfg_path),
            "--job-id",
            "JOB-001",
            "--synonyms",
            str(SYNONYMS_FILE),
            "--json",
        ]
    )
    assert code_review == 0
    review_out = json.loads(capsys.readouterr().out)
    assert Path(review_out["patch_path"]).is_file()
    assert review_out["docx_path"] is None
    assert review_out["requires_confirmation"] is True

    # 2) Modo --auto: gera cv_patch.json, renderiza .docx + .pdf mockado e atualiza SQLite
    monkeypatch.setattr(
        cli_module, "_create_ai_provider", lambda model: _FakeLLMProvider([valid_patch_json])
    )

    def _fake_pdf(docx_path: Path, pdf_path: Path | None = None, backend: str = "auto") -> Path:
        target = pdf_path or docx_path.with_suffix(".pdf")
        target.write_bytes(b"%PDF-1.4\n%fake\n")
        return target

    monkeypatch.setattr(cli_module, "convert_docx_to_pdf", _fake_pdf)

    code_auto = main(
        [
            "tailor-cv",
            "--config",
            str(cfg_path),
            "--job-id",
            "JOB-001",
            "--synonyms",
            str(SYNONYMS_FILE),
            "--auto",
            "--json",
        ]
    )
    assert code_auto == 0
    auto_out = json.loads(capsys.readouterr().out)
    assert Path(auto_out["docx_path"]).is_file()
    assert Path(auto_out["pdf_path"]).is_file()

    repo = JobRepository(tmp_path / "data" / "tracker.db")
    job = repo.get_job("JOB-001")
    assert job is not None
    assert job.curriculo_versao == auto_out["pdf_path"]
    assert job.score_ats == float(auto_out["ats_score"])

    # 3) Resposta alucinada persistente falha com código 1
    bad_patch = json.dumps({"skills": {"languages": ["Rust", "COBOL"]}})
    monkeypatch.setattr(
        cli_module, "_create_ai_provider", lambda model: _FakeLLMProvider([bad_patch, bad_patch])
    )
    code_bad = main(
        [
            "tailor-cv",
            "--config",
            str(cfg_path),
            "--job-id",
            "JOB-001",
            "--synonyms",
            str(SYNONYMS_FILE),
        ]
    )
    assert code_bad == 1
    assert capsys.readouterr().err.strip()


@pytest.mark.integration
def test_cli_sync_email_dry_run_and_apply_with_ai_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Testa sync-email determinístico (--dry-run) e aplicação com fallback de IA (--use-ai)."""
    cfg_path = _write_temp_config(tmp_path)
    repo = JobRepository(tmp_path / "data" / "tracker.db")
    repo.init_schema()
    repo.upsert_job(
        JobRecord(
            empresa="Acme Cloud",
            cargo="Senior Backend Engineer",
            status=JobStatus.CANDIDATURA_ENVIADA,
            plataforma="Greenhouse",
            url="https://boards.greenhouse.io/acmecloud/jobs/1",
        )
    )
    repo.upsert_job(
        JobRecord(
            empresa="TechNova Brasil",
            cargo="Pessoa Desenvolvedora Python",
            status=JobStatus.EM_ANALISE,
            plataforma="Gupy",
            url="https://technova.gupy.io/jobs/2",
        )
    )

    messages = [
        _load_email_fixture("greenhouse_interview.json"),
        _load_email_fixture("gupy_rejection.json"),
        _load_email_fixture("ambiguous_recruiter.json"),
        _load_email_fixture("unrelated_newsletter.json"),
    ]
    checkpoint_file = tmp_path / "data" / "email_checkpoint.json"
    next_cp = SyncCheckpoint(last_uid="108", updated_at="2026-12-15T00:00:00+00:00")
    monkeypatch.setattr(
        cli_module,
        "_create_email_client",
        lambda backend, **kw: _FakeEmailClient(messages, next_cp),
    )

    # 1) --dry-run não altera SQLite nem salva checkpoint
    dry_code = main(
        [
            "sync-email",
            "--config",
            str(cfg_path),
            "--checkpoint",
            str(checkpoint_file),
            "--dry-run",
            "--json",
        ]
    )
    assert dry_code == 0
    dry_out = json.loads(capsys.readouterr().out)
    assert dry_out["dry_run"] is True
    assert dry_out["ignored_count"] == 1
    assert len(dry_out["ambiguous"]) == 1
    assert not checkpoint_file.exists()
    job1_before = repo.get_job("JOB-001")
    assert job1_before is not None and job1_before.status is JobStatus.CANDIDATURA_ENVIADA

    # 2) Execução real com --use-ai aplica determinísticos + classifica ambíguo
    ai_email_response = json.dumps(
        {
            "suggested_status": "Entrevista RH",
            "matched_job_id": "JOB-001",
            "confidence": "medium",
            "reason": "Recrutadora da Acme Cloud solicitou alinhamento salarial.",
        }
    )
    monkeypatch.setattr(
        cli_module, "_create_ai_provider", lambda model: _FakeLLMProvider([ai_email_response])
    )
    apply_code = main(
        [
            "sync-email",
            "--config",
            str(cfg_path),
            "--checkpoint",
            str(checkpoint_file),
            "--use-ai",
            "--json",
        ]
    )
    assert apply_code == 0
    apply_out = json.loads(capsys.readouterr().out)
    assert apply_out["applied_count"] >= 2
    assert checkpoint_file.is_file()
    saved_cp = json.loads(checkpoint_file.read_text(encoding="utf-8"))
    assert saved_cp["last_uid"] == "108"

    job1 = repo.get_job("JOB-001")
    job2 = repo.get_job("JOB-002")
    assert job1 is not None and job1.status is JobStatus.ENTREVISTA_RH
    assert job1.ultimo_email_resumo is not None
    assert job2 is not None and job2.status is JobStatus.REJEITADA


@pytest.mark.integration
def test_cli_check_daily_with_playwright_fallback_and_daily_digest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Testa check-daily com fallback Playwright, preservação de aplicadas e daily_digest.md."""
    cfg_path = _write_temp_config(tmp_path)
    repo = JobRepository(tmp_path / "data" / "tracker.db")
    repo.init_schema()

    repo.upsert_job(
        JobRecord(
            empresa="SpaCorp",
            cargo="Dev Python",
            status=JobStatus.SALVA,
            url="https://jobs.example.com/spa-ok",
            proxima_acao="Revisar currículo antes de enviar",
        )
    )
    repo.upsert_job(
        JobRecord(
            empresa="ClosedSavedCorp",
            cargo="Backend",
            status=JobStatus.SALVA,
            url="https://jobs.example.com/closed-saved",
        )
    )
    repo.upsert_job(
        JobRecord(
            empresa="AppliedClosedCorp",
            cargo="Engenheiro",
            status=JobStatus.CANDIDATURA_ENVIADA,
            url="https://jobs.example.com/closed-applied",
        )
    )
    repo.upsert_job(
        JobRecord(
            empresa="CaptchaCorp",
            cargo="SRE",
            status=JobStatus.SALVA,
            url="https://jobs.example.com/captcha-gate",
        )
    )

    def _fake_http(url: str, *args: object, **kwargs: object) -> JobSnapshot:
        if "spa-ok" in url or "captcha-gate" in url:
            return JobSnapshot(url=url, final_url=url, outcome=ScrapeOutcome.NEEDS_BROWSER)
        if "closed" in url:
            return JobSnapshot(url=url, final_url=url, outcome=ScrapeOutcome.CLOSED)
        return JobSnapshot(url=url, final_url=url, outcome=ScrapeOutcome.OK)

    def _fake_playwright(url: str, user_data_dir: Path, **kwargs: object) -> JobSnapshot:
        if "captcha-gate" in url:
            return JobSnapshot(
                url=url,
                final_url=url,
                outcome=ScrapeOutcome.MANUAL_ACTION_REQUIRED,
                raw_metadata={
                    "fetched_via": "playwright",
                    "reason": "captcha_cloudflare_turnstile",
                },
            )
        return JobSnapshot(
            url=url,
            final_url=url,
            outcome=ScrapeOutcome.OK,
            raw_metadata={"fetched_via": "playwright"},
        )

    monkeypatch.setattr(cli_module, "fetch_job_url", _fake_http)
    monkeypatch.setattr(cli_module, "fetch_job_with_playwright", _fake_playwright)

    digest_path = tmp_path / "data" / "daily_digest.md"
    exit_code = main(
        [
            "check-daily",
            "--config",
            str(cfg_path),
            "--digest",
            str(digest_path),
            "--json",
        ]
    )
    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["checked_count"] == 4
    assert payload["playwright_count"] == 2
    assert digest_path.is_file()

    # Verificar transições no SQLite
    j1 = repo.get_job("JOB-001")
    j2 = repo.get_job("JOB-002")
    j3 = repo.get_job("JOB-003")
    j4 = repo.get_job("JOB-004")
    assert j1 is not None and j1.status is JobStatus.SALVA and j1.ultima_checagem is not None
    assert j2 is not None and j2.status is JobStatus.ENCERRADA
    assert j3 is not None and j3.status is JobStatus.CANDIDATURA_ENVIADA
    assert j4 is not None and j4.status is JobStatus.REQUER_ACAO_MANUAL

    digest_text = digest_path.read_text(encoding="utf-8")
    assert "ClosedSavedCorp" in digest_text
    assert "AppliedClosedCorp" in digest_text
    assert "CaptchaCorp" in digest_text
    assert "Revisar currículo antes de enviar" in digest_text
    assert (tmp_path / "data" / "vagas.xlsx").is_file()
