"""Testes unitários do provedor Gemini e da adaptação segura de currículo (cv_patch)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from cv_copilot.ai.provider import (
    DEFAULT_GEMINI_MODEL,
    GeminiProvider,
    LLMProviderError,
    parse_json_object,
)
from cv_copilot.ai.tailor import (
    CV_PATCH_JSON_SCHEMA,
    TailorResult,
    TailorValidationError,
    build_compact_tailor_payload,
    generate_tailored_patch,
)
from cv_copilot.resume import (
    AtsReport,
    CandidateInfo,
    MasterProfile,
    ValidatedPatch,
    load_master_profile,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_PROFILE_PATH = REPO_ROOT / "profiles" / "master_profile.example.yaml"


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


class _FakeInteractionResponse:
    def __init__(self, output_text: str | None) -> None:
        self.output_text = output_text


class _FakeInteractionsAPI:
    def __init__(self, output_text: str | None = "{}", *, error: Exception | None = None) -> None:
        self.output_text = output_text
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> _FakeInteractionResponse:
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return _FakeInteractionResponse(self.output_text)


class _FakeGenAIClient:
    def __init__(self, output_text: str | None = "{}", *, error: Exception | None = None) -> None:
        self.interactions = _FakeInteractionsAPI(output_text, error=error)


def _profile_with_full_pii() -> MasterProfile:
    base = load_master_profile(EXAMPLE_PROFILE_PATH)
    candidate = CandidateInfo(
        full_name="Maria Silva Secreta",
        headline=base.candidate.headline,
        location="Curitiba, PR",
        email="maria.secreta@exemplo.com",
        linkedin="https://linkedin.com/in/maria-secreta",
        github="https://github.com/maria-secreta",
        phone="+55 41 99999-0000",
        website="https://maria-secreta.dev",
    )
    return MasterProfile(
        version=base.version,
        language=base.language,
        candidate=candidate,
        summary_base=base.summary_base,
        experiences=base.experiences,
        projects=base.projects,
        skills=base.skills,
    )


@pytest.mark.unit
def test_default_gemini_model_uses_modern_flash_model() -> None:
    assert DEFAULT_GEMINI_MODEL == "gemini-3.8-flash"
    assert not DEFAULT_GEMINI_MODEL.startswith(("gemini-2.0", "gemini-2.5"))


@pytest.mark.unit
def test_gemini_provider_calls_interactions_api_with_schema() -> None:
    fake_client = _FakeGenAIClient(output_text='{"ok": true}')
    provider = GeminiProvider(client=fake_client)
    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}}

    raw = provider.generate_json(
        system_prompt="Responda apenas JSON.",
        user_prompt="Teste compacto",
        json_schema=schema,
    )

    assert raw == '{"ok": true}'
    assert len(fake_client.interactions.calls) == 1
    call = fake_client.interactions.calls[0]
    assert call["model"] == "gemini-3.8-flash"
    assert call["system_instruction"] == "Responda apenas JSON."
    assert call["input"] == "Teste compacto"
    assert call["store"] is False
    assert call["response_format"] == {
        "type": "text",
        "mime_type": "application/json",
        "schema": schema,
    }


@pytest.mark.unit
def test_gemini_provider_omits_response_format_when_schema_is_none() -> None:
    fake_client = _FakeGenAIClient(output_text='{"status": "ok"}')
    provider = GeminiProvider(client=fake_client)

    raw = provider.generate_json("sys", "usr", json_schema=None)

    assert raw == '{"status": "ok"}'
    call = fake_client.interactions.calls[0]
    assert "response_format" not in call


@pytest.mark.unit
def test_gemini_provider_raises_clear_error_when_api_key_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    provider = GeminiProvider()

    with pytest.raises(LLMProviderError, match="GEMINI_API_KEY"):
        provider.generate_json("sys", "usr")


@pytest.mark.unit
def test_gemini_provider_wraps_sdk_exception_in_provider_error() -> None:
    fake_client = _FakeGenAIClient(error=RuntimeError("timeout upstream"))
    provider = GeminiProvider(client=fake_client)

    with pytest.raises(LLMProviderError, match="timeout upstream"):
        provider.generate_json("sys", "usr")


@pytest.mark.unit
def test_parse_json_object_strips_markdown_fences_and_rejects_non_dict() -> None:
    fenced = '```json\n{"summary": "Texto limpo", "skills": {"languages": ["Python"]}}\n```'
    parsed = parse_json_object(fenced)
    assert parsed["summary"] == "Texto limpo"

    generic_fence = '```\n{"ok": 1}\n```'
    assert parse_json_object(generic_fence) == {"ok": 1}

    with pytest.raises(ValueError, match="objeto JSON"):
        parse_json_object('["nao", "eh", "dict"]')

    with pytest.raises(ValueError, match="JSON"):
        parse_json_object("isso nao eh json")


@pytest.mark.unit
def test_build_compact_tailor_payload_excludes_all_pii_and_truncates_job() -> None:
    profile = _profile_with_full_pii()
    long_job = "Python FastAPI Docker " + ("requisitos extras " * 250)
    ats_report = AtsReport(
        score=75,
        matched_keywords=["python", "fastapi"],
        missing_keywords=["kubernetes", "kafka"],
    )

    payload = build_compact_tailor_payload(
        profile,
        long_job,
        ats_report=ats_report,
        max_job_chars=300,
    )

    serialized = json.dumps(payload, ensure_ascii=False)
    for forbidden_pii in (
        "Maria Silva Secreta",
        "Curitiba, PR",
        "maria.secreta@exemplo.com",
        "linkedin.com/in/maria-secreta",
        "github.com/maria-secreta",
        "+55 41 99999-0000",
        "maria-secreta.dev",
    ):
        assert forbidden_pii not in serialized

    for forbidden_key in ("full_name", "email", "linkedin", "github", "location", "phone"):
        assert forbidden_key not in payload

    assert payload["language"] == "pt-BR"
    assert payload["headline"] == profile.candidate.headline
    assert payload["summary_base"] == profile.summary_base
    assert payload["experiences"][0]["id"] == "exp_01"
    assert payload["experiences"][0]["bullets"][0]["id"] == "exp_01_b1"
    assert payload["experiences"][0]["bullets"][0]["tags"] == [
        "python",
        "rest api",
        "pytest",
        "tdd",
    ]
    assert payload["projects"][0]["id"] == "proj_01"
    assert "languages" in payload["skills"]
    assert len(payload["job_summary"]) <= 300
    assert payload["ats_gaps"] == {
        "matched_keywords": ["python", "fastapi"],
        "missing_keywords": ["kubernetes", "kafka"],
    }


@pytest.mark.unit
def test_build_compact_tailor_payload_omits_ats_gaps_when_none() -> None:
    profile = load_master_profile(EXAMPLE_PROFILE_PATH)
    payload = build_compact_tailor_payload(profile, "Vaga Python Backend", ats_report=None)

    assert "ats_gaps" not in payload


@pytest.mark.unit
def test_generate_tailored_patch_happy_path_returns_validated_result() -> None:
    profile = load_master_profile(EXAMPLE_PROFILE_PATH)
    valid_patch = {
        "headline": "Backend Python Developer | FastAPI & TDD",
        "summary": "Desenvolvedor Python focado em APIs REST com FastAPI, Docker e pytest.",
        "experiences": [
            {
                "id": "exp_01",
                "bullets": [
                    {
                        "id": "exp_01_b1",
                        "text": (
                            "Criação de APIs REST em Python com testes automatizados em pytest."
                        ),
                    }
                ],
            }
        ],
        "skills": {
            "languages": ["Python", "SQL"],
            "frameworks_tools": ["FastAPI", "Docker", "pytest"],
        },
    }
    provider = FakeLLMProvider([f"```json\n{json.dumps(valid_patch, ensure_ascii=False)}\n```"])

    result = generate_tailored_patch(
        profile,
        "Buscamos dev Python com FastAPI, Docker e pytest.",
        provider=provider,
    )

    assert isinstance(result, TailorResult)
    assert isinstance(result.validated, ValidatedPatch)
    assert result.attempts == 1
    assert result.validated.headline == "Backend Python Developer | FastAPI & TDD"
    assert result.validated.bullet_updates["exp_01_b1"].startswith("Criação de APIs REST")
    assert provider.calls[0]["json_schema"] == CV_PATCH_JSON_SCHEMA


@pytest.mark.unit
def test_generate_tailored_patch_retries_once_after_hallucination_and_succeeds() -> None:
    profile = load_master_profile(EXAMPLE_PROFILE_PATH)
    hallucinated_patch = {
        "summary": "Especialista em Rust e Kubernetes.",
        "skills": {
            "languages": ["Python", "Rust"],
        },
    }
    fixed_patch = {
        "summary": "Desenvolvedor Python com experiência em APIs REST e pytest.",
        "skills": {
            "languages": ["Python", "SQL"],
        },
    }
    provider = FakeLLMProvider(
        [
            json.dumps(hallucinated_patch, ensure_ascii=False),
            json.dumps(fixed_patch, ensure_ascii=False),
        ]
    )

    result = generate_tailored_patch(
        profile,
        "Vaga Backend Python e Rust.",
        provider=provider,
        max_retries=1,
    )

    assert result.attempts == 2
    assert len(provider.calls) == 2
    assert result.validated.skills_override == {"languages": ["Python", "SQL"]}
    assert "Rust" in provider.calls[1]["user_prompt"]
    assert "HallucinationError" in provider.calls[1]["user_prompt"]


@pytest.mark.unit
def test_generate_tailored_patch_rejects_self_approved_new_skills_without_user_consent() -> None:
    profile = load_master_profile(EXAMPLE_PROFILE_PATH)
    smuggled_patch = {
        "skills": {"languages": ["Python", "Rust"]},
        "allowed_new_skills": ["Rust"],
    }
    provider = FakeLLMProvider([json.dumps(smuggled_patch, ensure_ascii=False)] * 2)

    with pytest.raises(TailorValidationError, match="allowed_new_skills"):
        generate_tailored_patch(profile, "Vaga Rust", provider=provider, max_retries=1)

    assert len(provider.calls) == 2


@pytest.mark.unit
def test_generate_tailored_patch_accepts_explicitly_allowed_new_skills() -> None:
    profile = load_master_profile(EXAMPLE_PROFILE_PATH)
    patch = {
        "skills": {"languages": ["Python", "Rust"]},
    }
    provider = FakeLLMProvider([json.dumps(patch, ensure_ascii=False)])

    result = generate_tailored_patch(
        profile,
        "Vaga Python e Rust",
        provider=provider,
        allowed_new_skills={"Rust"},
    )

    assert result.attempts == 1
    assert result.validated.skills_override == {"languages": ["Python", "Rust"]}


@pytest.mark.unit
def test_generate_tailored_patch_raises_tailor_validation_error_after_exhausting_retries() -> None:
    profile = load_master_profile(EXAMPLE_PROFILE_PATH)
    provider = FakeLLMProvider(["{json quebrado", "{ainda quebrado"])

    with pytest.raises(TailorValidationError, match="2 tentativa"):
        generate_tailored_patch(profile, "Vaga Python", provider=provider, max_retries=1)

    assert len(provider.calls) == 2
