"""Geração de cv_patch.json compacto com validação estrita anti-alucinação."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from cv_copilot.ai.provider import LLMProvider, parse_json_object
from cv_copilot.resume import (
    AtsReport,
    HallucinationError,
    MasterProfile,
    ValidatedPatch,
    validate_cv_patch,
)

_TAILOR_SYSTEM_PROMPT = (
    "Você adapta currículos com base EXCLUSIVAMENTE nos fatos fornecidos no perfil-mestre. "
    "Nunca invente empresas, cargos, datas, projetos, bullets ou habilidades ausentes. "
    "Reescreva apenas headline, summary, textos de bullets existentes (mantendo os IDs exatos), "
    "descrições de projetos existentes (mantendo os IDs exatos) e reordene skills já declaradas. "
    "Responda estritamente com um objeto JSON válido aderente ao schema."
)

CV_PATCH_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"},
        "summary": {"type": "string"},
        "experiences": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "bullets": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "id": {"type": "string"},
                                "text": {"type": "string"},
                            },
                            "required": ["id", "text"],
                        },
                    },
                },
                "required": ["id"],
            },
        },
        "projects": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "description": {"type": "string"},
                },
                "required": ["id"],
            },
        },
        "skills": {
            "type": "object",
            "additionalProperties": {
                "type": "array",
                "items": {"type": "string"},
            },
        },
    },
}


class TailorValidationError(ValueError):
    """Erro levantado quando a IA não produz um cv_patch válido após os retries permitidos."""


@dataclass(frozen=True)
class TailorResult:
    """Resultado validado da adaptação semântica de currículo."""

    patch: dict[str, Any]
    validated: ValidatedPatch
    attempts: int


def _compact_text(text: str, max_chars: int) -> str:
    if max_chars <= 0:
        raise ValueError("max_job_chars deve ser um inteiro positivo.")
    normalized = " ".join(text.split())
    if len(normalized) <= max_chars:
        return normalized
    return normalized[:max_chars].rstrip()


def _serialize_skills(profile: MasterProfile) -> dict[str, list[str]]:
    skills_map: dict[str, list[str]] = {}
    base_categories = (
        ("languages", profile.skills.languages),
        ("frameworks_tools", profile.skills.frameworks_tools),
        ("languages_spoken", profile.skills.languages_spoken),
        ("other", profile.skills.other),
    )
    for key, values in base_categories:
        if values:
            skills_map[key] = list(values)
    for extra_key in sorted(profile.skills.extra):
        extra_values = profile.skills.extra[extra_key]
        if extra_values:
            skills_map[extra_key] = list(extra_values)
    return skills_map


def build_compact_tailor_payload(
    profile: MasterProfile,
    job_text: str,
    ats_report: AtsReport | None = None,
    max_job_chars: int = 2500,
) -> dict[str, Any]:
    """Monta payload compacto sem PII contendo perfil relevante, vaga truncada e gaps ATS."""
    payload: dict[str, Any] = {
        "language": profile.language,
        "headline": profile.candidate.headline,
        "summary_base": profile.summary_base,
        "experiences": [
            {
                "id": exp.id,
                "company": exp.company,
                "role": exp.role,
                "period": exp.period,
                "bullets": [
                    {
                        "id": bullet.id,
                        "text": bullet.text,
                        "tags": list(bullet.tags),
                    }
                    for bullet in exp.bullets
                ],
            }
            for exp in profile.experiences
        ],
        "projects": [
            {
                "id": proj.id,
                "name": proj.name,
                "description": proj.description,
                "tags": list(proj.tags),
            }
            for proj in profile.projects
        ],
        "skills": _serialize_skills(profile),
        "job_summary": _compact_text(job_text, max_job_chars),
    }

    if ats_report is not None:
        payload["ats_gaps"] = {
            "matched_keywords": list(ats_report.matched_keywords),
            "missing_keywords": list(ats_report.missing_keywords),
        }

    return payload


def _reject_unauthorized_allowed_skills(
    parsed_patch: dict[str, Any],
    allowed_new_skills: set[str] | None,
) -> None:
    raw_allowed = parsed_patch.get("allowed_new_skills")
    if raw_allowed is None:
        return
    if not isinstance(raw_allowed, list) or not all(
        isinstance(item, str) and item.strip() for item in raw_allowed
    ):
        raise HallucinationError("'allowed_new_skills' deve ser uma lista de strings não vazias.")

    authorized = {skill.strip().lower() for skill in (allowed_new_skills or set()) if skill.strip()}
    unauthorized = [
        skill.strip() for skill in raw_allowed if skill.strip().lower() not in authorized
    ]
    if unauthorized:
        joined = ", ".join(unauthorized)
        raise HallucinationError(
            "A IA não pode auto-aprovar habilidades em 'allowed_new_skills' sem autorização "
            f"explícita do usuário: {joined}."
        )


def _build_retry_prompt(
    base_payload: dict[str, Any],
    error: Exception,
) -> str:
    retry_envelope = {
        "context": base_payload,
        "validation_error": {
            "error_type": type(error).__name__,
            "message": str(error),
            "instruction": (
                "Corrija estritamente a violação informada acima, mantendo apenas IDs e fatos "
                "presentes no perfil-mestre, e retorne somente o objeto JSON corrigido."
            ),
        },
    }
    return json.dumps(retry_envelope, ensure_ascii=False, separators=(",", ":"))


def generate_tailored_patch(
    profile: MasterProfile,
    job_text: str,
    provider: LLMProvider,
    ats_report: AtsReport | None = None,
    allowed_new_skills: set[str] | None = None,
    max_retries: int = 1,
) -> TailorResult:
    """Gera e valida um cv_patch contra o MasterProfile com retry controlado anti-alucinação."""
    if max_retries < 0:
        raise ValueError("max_retries deve ser maior ou igual a zero.")

    compact_payload = build_compact_tailor_payload(
        profile,
        job_text,
        ats_report=ats_report,
    )
    if allowed_new_skills:
        compact_payload["confirmed_new_skills"] = sorted(
            skill.strip() for skill in allowed_new_skills if skill.strip()
        )

    user_prompt = json.dumps(compact_payload, ensure_ascii=False, separators=(",", ":"))
    max_attempts = max_retries + 1
    last_error: Exception | None = None

    for attempt in range(1, max_attempts + 1):
        raw_response = provider.generate_json(
            system_prompt=_TAILOR_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            json_schema=CV_PATCH_JSON_SCHEMA,
        )
        try:
            parsed = parse_json_object(raw_response)
            _reject_unauthorized_allowed_skills(parsed, allowed_new_skills)
            validated = validate_cv_patch(
                profile,
                parsed,
                allowed_new_skills=allowed_new_skills,
            )
            return TailorResult(patch=parsed, validated=validated, attempts=attempt)
        except ValueError as exc:
            last_error = exc
            if attempt < max_attempts:
                user_prompt = _build_retry_prompt(compact_payload, exc)

    raise TailorValidationError(
        f"Falha ao gerar cv_patch válido após {max_attempts} tentativa(s): {last_error}"
    ) from last_error
