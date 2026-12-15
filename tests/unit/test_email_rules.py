"""Testes unitários offline para modelos, checkpoint e regras determinísticas de e-mail."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cv_copilot.core.models import JobRecord, JobStatus
from cv_copilot.email_sync.models import (
    EmailClassification,
    EmailMatchResult,
    EmailMessage,
    SyncCheckpoint,
    load_checkpoint,
    save_checkpoint,
)
from cv_copilot.email_sync.rules import (
    KNOWN_ATS_DOMAINS,
    classify_email_deterministic,
    extract_sender_domain,
    is_ats_sender,
)

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "emails"


def _load_email_fixture(name: str) -> EmailMessage:
    data = json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))
    return EmailMessage(**data)


def _sample_open_jobs() -> list[JobRecord]:
    return [
        JobRecord(
            id="job-acme-be",
            empresa="Acme Cloud",
            cargo="Senior Backend Engineer",
            status=JobStatus.CANDIDATURA_ENVIADA,
            plataforma="Greenhouse",
        ),
        JobRecord(
            id="job-acme-da",
            empresa="Acme Cloud",
            cargo="Data Analyst",
            status=JobStatus.EM_ANALISE,
            plataforma="Greenhouse",
        ),
        JobRecord(
            id="job-technova",
            empresa="TechNova Brasil",
            cargo="Pessoa Desenvolvedora Python",
            status=JobStatus.ENTREVISTA_RH,
            plataforma="Gupy",
        ),
        JobRecord(
            id="job-cloudscale",
            empresa="CloudScale",
            cargo="Data Engineer",
            status=JobStatus.ENTREVISTA_RH,
            plataforma="Lever",
        ),
        JobRecord(
            id="job-globalfin",
            empresa="GlobalFin",
            cargo="Analytics Engineer",
            status=JobStatus.CANDIDATURA_ENVIADA,
            plataforma="Workday",
        ),
        JobRecord(
            id="job-solucao",
            empresa="Solução Dados",
            cargo="Engenheiro de Dados Sênior",
            status=JobStatus.CANDIDATURA_ENVIADA,
            plataforma="Gupy",
        ),
    ]


@pytest.mark.unit
def test_checkpoint_load_missing_and_roundtrip(tmp_path: Path) -> None:
    """load_checkpoint retorna vazio quando ausente e preserva campos após save_checkpoint."""
    checkpoint_path = tmp_path / "state" / "email_checkpoint.json"

    empty = load_checkpoint(checkpoint_path)
    assert empty == SyncCheckpoint()
    assert empty.last_uid is None
    assert empty.last_history_id is None
    assert empty.updated_at is None

    saved = SyncCheckpoint(
        last_uid="452",
        last_history_id="987654",
        updated_at="2026-12-15T02:00:00+00:00",
    )
    save_checkpoint(checkpoint_path, saved)
    assert checkpoint_path.exists()

    loaded = load_checkpoint(checkpoint_path)
    assert loaded == saved


@pytest.mark.unit
@pytest.mark.parametrize(
    ("sender", "expected_domain"),
    [
        ("Acme Recruiting <no-reply@us.greenhouse-mail.io>", "us.greenhouse-mail.io"),
        ("jobs@GUPY.IO", "gupy.io"),
        ("<talent@hire.lever.co>", "hire.lever.co"),
        ("Recrutamento <contato@empresa.com.br>", "empresa.com.br"),
        ("invalid-sender-without-at", ""),
        ("", ""),
    ],
)
def test_extract_sender_domain(sender: str, expected_domain: str) -> None:
    """Extrai corretamente o domínio em minúsculas de diferentes formatos de remetente."""
    assert extract_sender_domain(sender) == expected_domain


@pytest.mark.unit
def test_known_ats_domains_and_is_ats_sender() -> None:
    """Reconhece domínios ATS exatos e subdomínios, rejeitando domínios falsos ou comuns."""
    expected_domains = {
        "greenhouse.io",
        "greenhouse-mail.io",
        "lever.co",
        "gupy.io",
        "myworkday.com",
        "myworkdayjobs.com",
        "ashbyhq.com",
        "linkedin.com",
        "smartrecruiters.com",
        "icims.com",
        "bamboohr.com",
        "recruitee.com",
        "workablemail.com",
    }
    assert expected_domains.issubset(KNOWN_ATS_DOMAINS)

    assert is_ats_sender("No Reply <no-reply@us.greenhouse-mail.io>") is True
    assert is_ats_sender("TechNova <nao-responda@mail.gupy.io>") is True
    assert is_ats_sender("CloudScale <no-reply@hire.lever.co>") is True
    assert is_ats_sender("globalfin@myworkday.com") is True
    assert is_ats_sender("jobs@notgreenhouse.io") is False
    assert is_ats_sender("newsletter@devdigest.example.com") is False
    assert is_ats_sender("malformed") is False


@pytest.mark.unit
def test_classify_greenhouse_interview_fixture() -> None:
    """Convite de entrevista inicial via Greenhouse classifica como ENTREVISTA_RH."""
    msg = _load_email_fixture("greenhouse_interview.json")
    result = classify_email_deterministic(msg, _sample_open_jobs())

    assert isinstance(result, EmailMatchResult)
    assert result.classification == EmailClassification.ENTREVISTA_RH
    assert result.suggested_status == JobStatus.ENTREVISTA_RH
    assert result.matched_job_id == "job-acme-be"
    assert result.matched_company == "Acme Cloud"
    assert result.confidence == "high"
    assert result.needs_ai is False
    assert result.reason


@pytest.mark.unit
def test_classify_gupy_rejection_fixture_prioritizes_rejection_over_past_interview() -> None:
    """Rejeição PT-BR da Gupy vence menção à entrevista anterior e marca REJEITADA."""
    msg = _load_email_fixture("gupy_rejection.json")
    result = classify_email_deterministic(msg, _sample_open_jobs())

    assert result.classification == EmailClassification.REJEITADA
    assert result.suggested_status == JobStatus.REJEITADA
    assert result.matched_job_id == "job-technova"
    assert result.matched_company == "TechNova Brasil"
    assert result.confidence == "high"
    assert result.needs_ai is False


@pytest.mark.unit
def test_classify_lever_technical_test_fixture() -> None:
    """Desafio técnico / take-home via Lever classifica como TESTE_CASE."""
    msg = _load_email_fixture("lever_technical_test.json")
    result = classify_email_deterministic(msg, _sample_open_jobs())

    assert result.classification == EmailClassification.TESTE_CASE
    assert result.suggested_status == JobStatus.TESTE_CASE
    assert result.matched_job_id == "job-cloudscale"
    assert result.matched_company == "CloudScale"
    assert result.confidence == "high"
    assert result.needs_ai is False


@pytest.mark.unit
def test_classify_workday_received_fixture() -> None:
    """Confirmação de candidatura recebida via Workday classifica como EM_ANALISE."""
    msg = _load_email_fixture("workday_received.json")
    result = classify_email_deterministic(msg, _sample_open_jobs())

    assert result.classification == EmailClassification.EM_ANALISE
    assert result.suggested_status == JobStatus.EM_ANALISE
    assert result.matched_job_id == "job-globalfin"
    assert result.matched_company == "GlobalFin"
    assert result.confidence == "high"
    assert result.needs_ai is False


@pytest.mark.unit
def test_classify_technical_interview_fixture() -> None:
    """Convite de entrevista técnica em PT-BR classifica como ENTREVISTA_TECNICA."""
    msg = _load_email_fixture("technical_interview.json")
    result = classify_email_deterministic(msg, _sample_open_jobs())

    assert result.classification == EmailClassification.ENTREVISTA_TECNICA
    assert result.suggested_status == JobStatus.ENTREVISTA_TECNICA
    assert result.matched_job_id == "job-acme-be"
    assert result.matched_company == "Acme Cloud"
    assert result.confidence == "high"
    assert result.needs_ai is False


@pytest.mark.unit
def test_classify_offer_proposal_fixture() -> None:
    """Proposta formal de emprego classifica como PROPOSTA."""
    msg = _load_email_fixture("offer_proposal.json")
    result = classify_email_deterministic(msg, _sample_open_jobs())

    assert result.classification == EmailClassification.PROPOSTA
    assert result.suggested_status == JobStatus.PROPOSTA
    assert result.matched_job_id == "job-cloudscale"
    assert result.matched_company == "CloudScale"
    assert result.confidence == "high"
    assert result.needs_ai is False


@pytest.mark.unit
def test_classify_ambiguous_recruiter_fixture_flags_needs_ai() -> None:
    """Mensagem ambígua de recrutadora ligada a vaga aberta retorna AMBIGUOUS com needs_ai=True."""
    msg = _load_email_fixture("ambiguous_recruiter.json")
    result = classify_email_deterministic(msg, _sample_open_jobs())

    assert result.classification == EmailClassification.AMBIGUOUS
    assert result.suggested_status is None
    assert result.matched_job_id in {"job-acme-be", "job-acme-da"}
    assert result.matched_company == "Acme Cloud"
    assert result.needs_ai is True


@pytest.mark.unit
def test_classify_unrelated_newsletter_fixture_is_ignored() -> None:
    """Newsletter comercial sem vínculo com vagas ou ATS retorna IGNORED com needs_ai=False."""
    msg = _load_email_fixture("unrelated_newsletter.json")
    result = classify_email_deterministic(msg, _sample_open_jobs())

    assert result.classification == EmailClassification.IGNORED
    assert result.suggested_status is None
    assert result.matched_job_id is None
    assert result.matched_company is None
    assert result.needs_ai is False


@pytest.mark.unit
def test_classify_accent_normalization_and_pt_br_proposal() -> None:
    """Normaliza acentos e caixa ao casar empresa e regras em português."""
    msg = EmailMessage(
        message_id="<solucao-offer@mail.gupy.io>",
        uid="201",
        sender="Time People <nao-responda@mail.gupy.io>",
        subject="PROPOSTA FORMAL - Engenheiro de Dados Senior na Solucao Dados",
        date="Tue, 15 Dec 2026 12:00:00 -0300",
        snippet="Parabens, voce foi aprovado no processo seletivo da Solucao Dados!",
        body=(
            "Ola Alex! Voce foi aprovado no processo seletivo e gostariamos de "
            "enviar nossa carta proposta para a vaga de Engenheiro de Dados Senior "
            "na Solucao Dados."
        ),
    )

    result = classify_email_deterministic(msg, _sample_open_jobs())

    assert result.classification == EmailClassification.PROPOSTA
    assert result.suggested_status == JobStatus.PROPOSTA
    assert result.matched_job_id == "job-solucao"
    assert result.matched_company == "Solução Dados"
    assert result.needs_ai is False


@pytest.mark.unit
def test_classify_disambiguates_multiple_roles_at_same_company() -> None:
    """Quando há duas vagas na mesma empresa, o cargo desempata o match corretamente."""
    msg = EmailMessage(
        message_id="<acme-da-case@us.greenhouse-mail.io>",
        uid="202",
        sender="Acme Cloud <no-reply@us.greenhouse-mail.io>",
        subject="Case prático - Data Analyst na Acme Cloud",
        date="Tue, 15 Dec 2026 14:00:00 -0300",
        snippet="Segue o estudo de caso prático para a vaga de Data Analyst...",
        body=(
            "Olá Alex, avançamos com seu perfil para Data Analyst na Acme Cloud. "
            "Segue o desafio técnico / case prático com prazo de entrega em 4 dias."
        ),
    )

    result = classify_email_deterministic(msg, _sample_open_jobs())

    assert result.classification == EmailClassification.TESTE_CASE
    assert result.suggested_status == JobStatus.TESTE_CASE
    assert result.matched_job_id == "job-acme-da"
    assert result.matched_company == "Acme Cloud"


@pytest.mark.unit
def test_classify_does_not_cross_match_different_company_on_same_ats() -> None:
    """E-mail de ATS para outra empresa não deve ser atribuído a vaga aberta diferente."""
    msg = EmailMessage(
        message_id="<other-gupy@mail.gupy.io>",
        uid="203",
        sender="Outra Empresa via Gupy <nao-responda@mail.gupy.io>",
        subject="Recebemos sua candidatura - Outra Empresa",
        date="Tue, 15 Dec 2026 15:00:00 -0300",
        snippet="Recebemos sua candidatura para a vaga na Outra Empresa.",
        body="Olá, recebemos sua candidatura para analista na Outra Empresa.",
    )

    result = classify_email_deterministic(msg, _sample_open_jobs())

    assert result.classification == EmailClassification.EM_ANALISE
    assert result.suggested_status == JobStatus.EM_ANALISE
    assert result.matched_job_id is None
    assert result.matched_company is None
    assert result.confidence == "medium"
    assert result.needs_ai is False


@pytest.mark.unit
def test_classify_ambiguous_ats_portal_notification_without_company_match() -> None:
    """Notificação genérica de ATS sem mudança clara de status marca AMBIGUOUS com needs_ai=True."""
    msg = EmailMessage(
        message_id="<generic-ats@greenhouse.io>",
        uid="204",
        sender="Candidate Portal <no-reply@greenhouse.io>",
        subject="New message waiting in your candidate portal",
        date="Tue, 15 Dec 2026 16:00:00 +0000",
        snippet="Please sign in to view an important update regarding your candidacy.",
        body="Hello, you have a new message waiting in your candidate portal.",
    )

    result = classify_email_deterministic(msg, _sample_open_jobs())

    assert result.classification == EmailClassification.AMBIGUOUS
    assert result.suggested_status is None
    assert result.matched_job_id is None
    assert result.needs_ai is True
