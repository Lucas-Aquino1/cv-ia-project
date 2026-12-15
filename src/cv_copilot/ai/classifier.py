"""Classificador semântico de e-mails ambíguos e extrator de vagas não estruturadas."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from cv_copilot.ai.provider import LLMProvider, parse_json_object
from cv_copilot.core.models import JobRecord, JobStatus

_VALID_CONFIDENCES: frozenset[str] = frozenset({"low", "medium", "high"})
_VALID_LANGUAGES: frozenset[str] = frozenset({"pt-BR", "en"})
_MAX_EMAIL_SNIPPET_CHARS = 600
_MAX_RAW_JOB_CHARS = 3000

_EMAIL_SYSTEM_PROMPT = (
    "Você classifica e-mails ambíguos de processos seletivos comparando-os apenas com as vagas "
    "abertas fornecidas. Nunca invente IDs de vaga nem status fora do conjunto permitido: "
    f"{', '.join(status.value for status in JobStatus)}. "
    "Se o e-mail não corresponder a nenhuma vaga aberta, retorne suggested_status e matched_job_id "
    "como null. Responda estritamente com um objeto JSON válido."
)

_UNSTRUCTURED_JOB_SYSTEM_PROMPT = (
    "Você extrai campos estruturados de descrições brutas de vagas de emprego. "
    "Use 'pt-BR' para vagas em português e 'en' para vagas em inglês no campo 'idioma'. "
    "Nunca invente informações ausentes; use string vazia quando localidade ou modelo_trabalho "
    "não estiverem explícitos. Responda estritamente com um objeto JSON válido."
)

EMAIL_CLASSIFICATION_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "suggested_status": {
            "type": ["string", "null"],
            "enum": [*(status.value for status in JobStatus), None],
        },
        "matched_job_id": {"type": ["string", "null"]},
        "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
        "reason": {"type": "string"},
    },
    "required": ["suggested_status", "matched_job_id", "confidence", "reason"],
}

UNSTRUCTURED_JOB_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "empresa": {"type": "string"},
        "cargo": {"type": "string"},
        "idioma": {"type": "string", "enum": ["pt-BR", "en"]},
        "modelo_trabalho": {"type": "string"},
        "localidade": {"type": "string"},
        "required_skills": {"type": "array", "items": {"type": "string"}},
        "nice_to_have_skills": {"type": "array", "items": {"type": "string"}},
        "summary": {"type": "string"},
    },
    "required": [
        "empresa",
        "cargo",
        "idioma",
        "modelo_trabalho",
        "localidade",
        "required_skills",
        "nice_to_have_skills",
        "summary",
    ],
}


@dataclass(frozen=True)
class EmailAiClassification:
    """Resultado validado da classificação semântica de um e-mail ambíguo."""

    suggested_status: JobStatus | None
    matched_job_id: str | None
    confidence: str
    reason: str


@dataclass(frozen=True)
class UnstructuredJobExtraction:
    """Campos estruturados extraídos de uma vaga colada em texto livre."""

    empresa: str
    cargo: str
    idioma: str
    modelo_trabalho: str
    localidade: str
    required_skills: list[str]
    nice_to_have_skills: list[str]
    summary: str


def _truncate_text(text: str, max_chars: int) -> str:
    normalized = " ".join(text.split())
    if len(normalized) <= max_chars:
        return normalized
    return normalized[:max_chars].rstrip()


def _build_retry_payload(base_payload: dict[str, Any], error: Exception) -> str:
    envelope = {
        "context": base_payload,
        "validation_error": {
            "error_type": type(error).__name__,
            "message": str(error),
            "instruction": (
                "Corrija exatamente o erro de validação indicado acima e retorne apenas "
                "um objeto JSON válido."
            ),
        },
    }
    return json.dumps(envelope, ensure_ascii=False, separators=(",", ":"))


def _parse_optional_status(raw_status: Any) -> JobStatus | None:
    if raw_status is None:
        return None
    if not isinstance(raw_status, str):
        raise ValueError("Campo 'suggested_status' deve ser string de JobStatus ou null.")
    cleaned = raw_status.strip()
    if not cleaned:
        return None
    try:
        return JobStatus(cleaned)
    except ValueError:
        upper_key = cleaned.upper()
        if upper_key in JobStatus.__members__:
            return JobStatus[upper_key]
        raise ValueError(f"Status sugerido inválido: '{cleaned}'.") from None


def _validate_email_classification(
    parsed: dict[str, Any],
    valid_job_ids: set[str],
) -> EmailAiClassification:
    suggested_status = _parse_optional_status(parsed.get("suggested_status"))

    raw_job_id = parsed.get("matched_job_id")
    matched_job_id: str | None
    if raw_job_id is None or (isinstance(raw_job_id, str) and not raw_job_id.strip()):
        matched_job_id = None
    elif isinstance(raw_job_id, str):
        candidate_id = raw_job_id.strip()
        if candidate_id not in valid_job_ids:
            raise ValueError(
                f"ID de vaga inexistente nas vagas abertas fornecidas: '{candidate_id}'."
            )
        matched_job_id = candidate_id
    else:
        raise ValueError("Campo 'matched_job_id' deve ser string ou null.")

    raw_confidence = parsed.get("confidence")
    if not isinstance(raw_confidence, str):
        raise ValueError("Campo 'confidence' deve ser string ('low', 'medium' ou 'high').")
    confidence = raw_confidence.strip().lower()
    if confidence not in _VALID_CONFIDENCES:
        raise ValueError(
            f"Valor inválido para 'confidence': '{raw_confidence}'. "
            "Valores aceitos: low, medium, high."
        )

    raw_reason = parsed.get("reason")
    if not isinstance(raw_reason, str) or not raw_reason.strip():
        raise ValueError("Campo 'reason' deve ser um texto não vazio.")

    return EmailAiClassification(
        suggested_status=suggested_status,
        matched_job_id=matched_job_id,
        confidence=confidence,
        reason=raw_reason.strip(),
    )


def classify_ambiguous_email(
    subject: str,
    sender: str,
    snippet: str,
    open_jobs: list[JobRecord],
    provider: LLMProvider,
    max_retries: int = 1,
) -> EmailAiClassification:
    """Classifica um e-mail ambíguo cruzando-o apenas com a lista resumida de vagas abertas."""
    if max_retries < 0:
        raise ValueError("max_retries deve ser maior ou igual a zero.")

    base_payload: dict[str, Any] = {
        "subject": " ".join(subject.split()),
        "sender": " ".join(sender.split()),
        "snippet": _truncate_text(snippet, _MAX_EMAIL_SNIPPET_CHARS),
        "open_jobs": [
            {
                "id": job.id,
                "empresa": job.empresa,
                "cargo": job.cargo,
                "status": job.status.value,
            }
            for job in open_jobs
        ],
    }
    valid_job_ids = {job.id for job in open_jobs}
    user_prompt = json.dumps(base_payload, ensure_ascii=False, separators=(",", ":"))
    max_attempts = max_retries + 1
    last_error: Exception | None = None

    for attempt in range(1, max_attempts + 1):
        raw_response = provider.generate_json(
            system_prompt=_EMAIL_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            json_schema=EMAIL_CLASSIFICATION_JSON_SCHEMA,
        )
        try:
            parsed = parse_json_object(raw_response)
            return _validate_email_classification(parsed, valid_job_ids)
        except ValueError as exc:
            last_error = exc
            if attempt < max_attempts:
                user_prompt = _build_retry_payload(base_payload, exc)

    raise ValueError(
        f"Falha ao classificar e-mail ambíguo após {max_attempts} tentativa(s): {last_error}"
    ) from last_error


def _require_non_empty_text(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Campo obrigatório '{key}' deve ser uma string não vazia.")
    return value.strip()


def _optional_text(data: dict[str, Any], key: str) -> str:
    value = data.get(key, "")
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"Campo '{key}' deve ser uma string.")
    return value.strip()


def _validate_skills_array(data: dict[str, Any], key: str) -> list[str]:
    raw_value = data.get(key, [])
    if raw_value is None:
        return []
    if not isinstance(raw_value, list):
        raise ValueError(f"Campo '{key}' deve ser uma lista de strings.")

    cleaned: list[str] = []
    seen: set[str] = set()
    for item in raw_value:
        if not isinstance(item, str):
            raise ValueError(f"Todos os itens de '{key}' devem ser strings.")
        skill = item.strip()
        if skill and skill.lower() not in seen:
            seen.add(skill.lower())
            cleaned.append(skill)
    return cleaned


def _validate_unstructured_job(parsed: dict[str, Any]) -> UnstructuredJobExtraction:
    empresa = _require_non_empty_text(parsed, "empresa")
    cargo = _require_non_empty_text(parsed, "cargo")
    idioma = _require_non_empty_text(parsed, "idioma")
    if idioma not in _VALID_LANGUAGES:
        raise ValueError(f"Valor inválido para 'idioma': '{idioma}'. Valores aceitos: pt-BR ou en.")

    modelo_trabalho = _optional_text(parsed, "modelo_trabalho")
    localidade = _optional_text(parsed, "localidade")
    required_skills = _validate_skills_array(parsed, "required_skills")
    nice_to_have_skills = _validate_skills_array(parsed, "nice_to_have_skills")
    summary = _require_non_empty_text(parsed, "summary")

    return UnstructuredJobExtraction(
        empresa=empresa,
        cargo=cargo,
        idioma=idioma,
        modelo_trabalho=modelo_trabalho,
        localidade=localidade,
        required_skills=required_skills,
        nice_to_have_skills=nice_to_have_skills,
        summary=summary,
    )


def extract_unstructured_job(
    raw_text: str,
    provider: LLMProvider,
    max_retries: int = 1,
) -> UnstructuredJobExtraction:
    """Extrai dados estruturados de uma vaga em texto bruto truncado a 3000 caracteres."""
    if max_retries < 0:
        raise ValueError("max_retries deve ser maior ou igual a zero.")

    base_payload: dict[str, Any] = {
        "raw_text": _truncate_text(raw_text, _MAX_RAW_JOB_CHARS),
    }
    user_prompt = json.dumps(base_payload, ensure_ascii=False, separators=(",", ":"))
    max_attempts = max_retries + 1
    last_error: Exception | None = None

    for attempt in range(1, max_attempts + 1):
        raw_response = provider.generate_json(
            system_prompt=_UNSTRUCTURED_JOB_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            json_schema=UNSTRUCTURED_JOB_JSON_SCHEMA,
        )
        try:
            parsed = parse_json_object(raw_response)
            return _validate_unstructured_job(parsed)
        except ValueError as exc:
            last_error = exc
            if attempt < max_attempts:
                user_prompt = _build_retry_payload(base_payload, exc)

    raise ValueError(
        f"Falha ao extrair vaga estruturada após {max_attempts} tentativa(s): {last_error}"
    ) from last_error
