"""Testes unitários do classificador de e-mails ambíguos e extrator de vagas brutas."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import pytest

import cv_copilot.ai as ai_pkg
from cv_copilot.ai.classifier import (
    EmailAiClassification,
    UnstructuredJobExtraction,
    classify_ambiguous_email,
    extract_unstructured_job,
)
from cv_copilot.core.models import JobRecord, JobStatus


@dataclass
class FakeLLMProvider:
    """Provedor fake determinístico (0 tokens, 0 rede) para testes unitários."""

    responses: list[str]
    calls: list[dict[str, Any]] = field(default_factory=list)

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
        index = min(len(self.calls) - 1, len(self.responses) - 1)
        return self.responses[index]


def _sample_open_jobs() -> list[JobRecord]:
    return [
        JobRecord(
            id="job-acme-01",
            empresa="Acme Tech",
            cargo="Backend Python Engineer",
            status=JobStatus.CANDIDATURA_ENVIADA,
            url="https://acme.example.com/jobs/1",
            observacoes="Nota privada que não deve ir no payload compacto",
        ),
        JobRecord(
            id="job-beta-02",
            empresa="Beta Data",
            cargo="Data Engineer",
            status=JobStatus.EM_ANALISE,
            url="https://beta.example.com/jobs/2",
        ),
    ]


@pytest.mark.unit
def test_classify_ambiguous_email_returns_valid_status_and_compact_payload() -> None:
    open_jobs = _sample_open_jobs()
    long_snippet = "Olá! Gostaríamos de conversar sobre próximos passos. " + ("detalhe " * 150)
    response = {
        "suggested_status": "Entrevista RH",
        "matched_job_id": "job-acme-01",
        "confidence": "high",
        "reason": "Recrutadora da Acme Tech convidou para conversa inicial.",
    }
    provider = FakeLLMProvider([json.dumps(response, ensure_ascii=False)])

    result = classify_ambiguous_email(
        subject="Próximos passos — Processo Seletivo",
        sender="recruiting@acmetech.com",
        snippet=long_snippet,
        open_jobs=open_jobs,
        provider=provider,
    )

    assert isinstance(result, EmailAiClassification)
    assert result.suggested_status is JobStatus.ENTREVISTA_RH
    assert result.matched_job_id == "job-acme-01"
    assert result.confidence == "high"
    assert "Acme Tech" in result.reason

    sent_payload = json.loads(provider.calls[0]["user_prompt"])
    assert len(sent_payload["snippet"]) <= 600
    assert sent_payload["open_jobs"] == [
        {
            "id": "job-acme-01",
            "empresa": "Acme Tech",
            "cargo": "Backend Python Engineer",
            "status": "Candidatura Enviada",
        },
        {
            "id": "job-beta-02",
            "empresa": "Beta Data",
            "cargo": "Data Engineer",
            "status": "Em Análise",
        },
    ]
    assert "Nota privada" not in provider.calls[0]["user_prompt"]


@pytest.mark.unit
def test_classify_ambiguous_email_accepts_null_status_and_job_when_unrelated() -> None:
    provider = FakeLLMProvider(
        [
            json.dumps(
                {
                    "suggested_status": None,
                    "matched_job_id": None,
                    "confidence": "low",
                    "reason": "Newsletter genérica sem relação com vagas abertas.",
                },
                ensure_ascii=False,
            )
        ]
    )

    result = classify_ambiguous_email(
        subject="Resumo semanal de tecnologia",
        sender="news@digest.io",
        snippet="Confira as novidades da semana.",
        open_jobs=_sample_open_jobs(),
        provider=provider,
    )

    assert result.suggested_status is None
    assert result.matched_job_id is None
    assert result.confidence == "low"


@pytest.mark.unit
def test_classify_ambiguous_email_retries_when_model_invents_job_id() -> None:
    invalid_response = {
        "suggested_status": "Teste/Case",
        "matched_job_id": "job-inventado-999",
        "confidence": "medium",
        "reason": "Envio de desafio técnico.",
    }
    valid_response = {
        "suggested_status": "Teste/Case",
        "matched_job_id": "job-beta-02",
        "confidence": "medium",
        "reason": "Desafio técnico da Beta Data.",
    }
    provider = FakeLLMProvider(
        [
            json.dumps(invalid_response, ensure_ascii=False),
            json.dumps(valid_response, ensure_ascii=False),
        ]
    )

    result = classify_ambiguous_email(
        subject="Desafio técnico",
        sender="talent@betadata.io",
        snippet="Segue o link do case técnico de dados.",
        open_jobs=_sample_open_jobs(),
        provider=provider,
        max_retries=1,
    )

    assert len(provider.calls) == 2
    assert "job-inventado-999" in provider.calls[1]["user_prompt"]
    assert result.matched_job_id == "job-beta-02"
    assert result.suggested_status is JobStatus.TESTE_CASE


@pytest.mark.unit
def test_classify_ambiguous_email_fails_when_invalid_status_persists() -> None:
    bad_response = json.dumps(
        {
            "suggested_status": "Status Inventado",
            "matched_job_id": "job-acme-01",
            "confidence": "high",
            "reason": "Teste",
        },
        ensure_ascii=False,
    )
    provider = FakeLLMProvider([bad_response, bad_response])

    with pytest.raises(ValueError, match="Status"):
        classify_ambiguous_email(
            subject="Atualização",
            sender="hr@acmetech.com",
            snippet="Mensagem ambígua.",
            open_jobs=_sample_open_jobs(),
            provider=provider,
            max_retries=1,
        )

    assert len(provider.calls) == 2


@pytest.mark.unit
def test_extract_unstructured_job_parses_fields_and_truncates_raw_text() -> None:
    long_raw_text = "Vaga Backend Python na Nubank. " + ("Descrição extensa da vaga. " * 200)
    response = {
        "empresa": "Nubank",
        "cargo": "Software Engineer Python",
        "idioma": "pt-BR",
        "modelo_trabalho": "Híbrido",
        "localidade": "São Paulo, SP",
        "required_skills": ["Python", "SQL", "Docker"],
        "nice_to_have_skills": ["Kafka", "Kubernetes"],
        "summary": "Atuação no backend de APIs financeiras com Python e SQL.",
    }
    provider = FakeLLMProvider([json.dumps(response, ensure_ascii=False)])

    extraction = extract_unstructured_job(long_raw_text, provider=provider)

    assert isinstance(extraction, UnstructuredJobExtraction)
    assert extraction.empresa == "Nubank"
    assert extraction.cargo == "Software Engineer Python"
    assert extraction.idioma == "pt-BR"
    assert extraction.modelo_trabalho == "Híbrido"
    assert extraction.localidade == "São Paulo, SP"
    assert extraction.required_skills == ["Python", "SQL", "Docker"]
    assert extraction.nice_to_have_skills == ["Kafka", "Kubernetes"]
    assert extraction.summary.startswith("Atuação no backend")

    sent_payload = json.loads(provider.calls[0]["user_prompt"])
    assert len(sent_payload["raw_text"]) <= 3000


@pytest.mark.unit
def test_extract_unstructured_job_retries_on_invalid_language_and_succeeds() -> None:
    invalid_lang = {
        "empresa": "Global Corp",
        "cargo": "Backend Engineer",
        "idioma": "es",
        "modelo_trabalho": "Remoto",
        "localidade": "Remote",
        "required_skills": ["Python"],
        "nice_to_have_skills": [],
        "summary": "Backend engineer role.",
    }
    valid_lang = {**invalid_lang, "idioma": "en"}
    provider = FakeLLMProvider(
        [
            json.dumps(invalid_lang, ensure_ascii=False),
            json.dumps(valid_lang, ensure_ascii=False),
        ]
    )

    extraction = extract_unstructured_job(
        "We are hiring a remote Backend Engineer with Python.",
        provider=provider,
        max_retries=1,
    )

    assert len(provider.calls) == 2
    assert "idioma" in provider.calls[1]["user_prompt"]
    assert extraction.idioma == "en"


@pytest.mark.unit
def test_extract_unstructured_job_raises_value_error_after_exhausting_retries() -> None:
    provider = FakeLLMProvider(["not-json", '{"empresa": "X", "cargo": "Dev", "idioma": "fr"}'])

    with pytest.raises(ValueError, match="idioma"):
        extract_unstructured_job("Texto bruto da vaga", provider=provider, max_retries=1)

    assert len(provider.calls) == 2


@pytest.mark.unit
def test_ai_package_exports_all_public_symbols() -> None:
    expected = {
        "DEFAULT_GEMINI_MODEL",
        "EmailAiClassification",
        "GeminiProvider",
        "LLMProvider",
        "LLMProviderError",
        "TailorResult",
        "TailorValidationError",
        "UnstructuredJobExtraction",
        "build_compact_tailor_payload",
        "classify_ambiguous_email",
        "extract_unstructured_job",
        "generate_tailored_patch",
        "parse_json_object",
    }
    assert expected.issubset(set(ai_pkg.__all__))
    for symbol in expected:
        assert hasattr(ai_pkg, symbol)
