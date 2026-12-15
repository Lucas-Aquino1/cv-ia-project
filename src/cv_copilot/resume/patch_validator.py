"""Validador estrito anti-alucinação para patches de currículo (cv_patch.json)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from cv_copilot.resume.profile import MasterProfile

_IMMUTABLE_CANDIDATE_FIELDS: tuple[str, ...] = (
    "full_name",
    "location",
    "email",
    "linkedin",
    "github",
    "phone",
    "website",
)
_IMMUTABLE_EXPERIENCE_FIELDS: tuple[str, ...] = ("company", "role", "period")


class HallucinationError(ValueError):
    """Erro levantado quando um patch tenta fabricar ou adulterar fatos do perfil-mestre."""


@dataclass(frozen=True)
class ValidatedPatch:
    """Representação validada de um cv_patch pronto para renderização determinística."""

    headline: str | None = None
    summary: str | None = None
    bullet_updates: dict[str, str] = field(default_factory=dict)
    experience_order: list[str] | None = None
    project_updates: dict[str, str] = field(default_factory=dict)
    project_order: list[str] | None = None
    skills_override: dict[str, list[str]] | list[str] | None = None
    allowed_new_skills: list[str] = field(default_factory=list)


def _normalize_optional_text(value: Any, field_name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise HallucinationError(f"Campo '{field_name}' deve ser texto não vazio.")
    return value.strip()


def _validate_candidate_section(profile: MasterProfile, raw_candidate: Any) -> str | None:
    if raw_candidate is None:
        return None
    if not isinstance(raw_candidate, dict):
        raise HallucinationError("Seção 'candidate' no patch deve ser um mapeamento.")

    for field_name in _IMMUTABLE_CANDIDATE_FIELDS:
        if field_name in raw_candidate:
            incoming = str(raw_candidate[field_name]).strip()
            original = getattr(profile.candidate, field_name).strip()
            if incoming != original:
                raise HallucinationError(
                    f"Alteração não permitida em candidate.{field_name}: "
                    f"esperado '{original}', recebido '{incoming}'."
                )

    return _normalize_optional_text(raw_candidate.get("headline"), "candidate.headline")


def _validate_experiences(
    profile: MasterProfile,
    raw_experiences: Any,
    bullet_updates: dict[str, str],
) -> list[str] | None:
    if raw_experiences is None:
        return None
    if not isinstance(raw_experiences, list):
        raise HallucinationError("Seção 'experiences' no patch deve ser uma lista.")

    exp_by_id = {exp.id: exp for exp in profile.experiences}
    order: list[str] = []
    seen_ids: set[str] = set()

    for item in raw_experiences:
        if not isinstance(item, dict):
            raise HallucinationError("Cada item em 'experiences' deve ser um mapeamento.")

        exp_id = item.get("id")
        if not isinstance(exp_id, str) or exp_id not in exp_by_id:
            raise HallucinationError(f"Experiência inexistente no perfil-mestre: '{exp_id}'.")
        if exp_id in seen_ids:
            raise HallucinationError(f"Experiência duplicada no patch: '{exp_id}'.")
        seen_ids.add(exp_id)
        order.append(exp_id)

        original_exp = exp_by_id[exp_id]
        for field_name in _IMMUTABLE_EXPERIENCE_FIELDS:
            if field_name in item and item[field_name] is not None:
                incoming = str(item[field_name]).strip()
                original_val = getattr(original_exp, field_name).strip()
                if incoming != original_val:
                    raise HallucinationError(
                        f"Alteração proibida em '{field_name}' da experiência '{exp_id}': "
                        f"esperado '{original_val}', recebido '{incoming}'."
                    )

        raw_bullets = item.get("bullets")
        if raw_bullets is None:
            continue
        if not isinstance(raw_bullets, list):
            raise HallucinationError(
                f"Campo 'bullets' da experiência '{exp_id}' deve ser uma lista."
            )

        allowed_bullets = {bullet.id for bullet in original_exp.bullets}
        for raw_bullet in raw_bullets:
            if not isinstance(raw_bullet, dict):
                raise HallucinationError(
                    f"Bullet inválido na experiência '{exp_id}': esperado mapeamento."
                )
            bullet_id = raw_bullet.get("id")
            if not isinstance(bullet_id, str) or bullet_id not in allowed_bullets:
                raise HallucinationError(
                    f"Bullet inexistente na experiência '{exp_id}': '{bullet_id}'."
                )
            text = _normalize_optional_text(raw_bullet.get("text"), f"bullets.{bullet_id}.text")
            if text is not None:
                bullet_updates[bullet_id] = text

    return order if order else None


def _validate_root_bullets(
    profile: MasterProfile,
    raw_bullets: Any,
    bullet_updates: dict[str, str],
) -> None:
    if raw_bullets is None:
        return

    all_bullet_ids = {bullet.id for exp in profile.experiences for bullet in exp.bullets}

    if isinstance(raw_bullets, dict):
        items = raw_bullets.items()
    elif isinstance(raw_bullets, list):
        pairs: list[tuple[Any, Any]] = []
        for entry in raw_bullets:
            if not isinstance(entry, dict):
                raise HallucinationError("Cada item em 'bullets' deve ser um mapeamento.")
            pairs.append((entry.get("id"), entry.get("text")))
        items = pairs
    else:
        raise HallucinationError("Seção 'bullets' no patch deve ser lista ou mapeamento.")

    for bullet_id, raw_text in items:
        if not isinstance(bullet_id, str) or bullet_id not in all_bullet_ids:
            raise HallucinationError(f"Bullet inexistente no perfil-mestre: '{bullet_id}'.")
        text = _normalize_optional_text(raw_text, f"bullets.{bullet_id}")
        if text is not None:
            bullet_updates[bullet_id] = text


def _validate_projects(
    profile: MasterProfile,
    raw_projects: Any,
) -> tuple[dict[str, str], list[str] | None]:
    if raw_projects is None:
        return {}, None
    if not isinstance(raw_projects, list):
        raise HallucinationError("Seção 'projects' no patch deve ser uma lista.")

    proj_by_id = {proj.id: proj for proj in profile.projects}
    updates: dict[str, str] = {}
    order: list[str] = []
    seen_ids: set[str] = set()

    for item in raw_projects:
        if not isinstance(item, dict):
            raise HallucinationError("Cada item em 'projects' deve ser um mapeamento.")
        proj_id = item.get("id")
        if not isinstance(proj_id, str) or proj_id not in proj_by_id:
            raise HallucinationError(f"Projeto inexistente no perfil-mestre: '{proj_id}'.")
        if proj_id in seen_ids:
            raise HallucinationError(f"Projeto duplicado no patch: '{proj_id}'.")
        seen_ids.add(proj_id)
        order.append(proj_id)

        original_proj = proj_by_id[proj_id]
        if "name" in item and item["name"] is not None:
            incoming_name = str(item["name"]).strip()
            if incoming_name != original_proj.name.strip():
                raise HallucinationError(
                    f"Alteração proibida em 'name' do projeto '{proj_id}': "
                    f"esperado '{original_proj.name}', recebido '{incoming_name}'."
                )

        description = _normalize_optional_text(
            item.get("description"), f"projects.{proj_id}.description"
        )
        if description is not None:
            updates[proj_id] = description

    return updates, (order if order else None)


def _validate_skill_list(skills: Any, allowed_terms: set[str], context: str) -> list[str]:
    if not isinstance(skills, list):
        raise HallucinationError(f"Campo '{context}' deve ser uma lista de habilidades.")

    cleaned: list[str] = []
    for raw_skill in skills:
        if not isinstance(raw_skill, str) or not raw_skill.strip():
            raise HallucinationError(f"Habilidade inválida em '{context}'.")
        skill = raw_skill.strip()
        if skill.lower() not in allowed_terms:
            raise HallucinationError(
                f"Habilidade não comprovada no perfil-mestre: '{skill}'. "
                "Confirme explicitamente em 'allowed_new_skills' para incluí-la."
            )
        cleaned.append(skill)
    return cleaned


def _validate_skills(
    profile: MasterProfile,
    raw_skills: Any,
    confirmed_new_skills: list[str],
) -> dict[str, list[str]] | list[str] | None:
    if raw_skills is None:
        return None

    allowed_terms = profile.declared_skill_terms() | {
        skill.strip().lower() for skill in confirmed_new_skills
    }

    if isinstance(raw_skills, list):
        return _validate_skill_list(raw_skills, allowed_terms, "skills")

    if isinstance(raw_skills, dict):
        validated_map: dict[str, list[str]] = {}
        for category, items in raw_skills.items():
            if not isinstance(category, str) or not category.strip():
                raise HallucinationError("Categoria inválida em 'skills'.")
            validated_map[category.strip()] = _validate_skill_list(
                items, allowed_terms, f"skills.{category}"
            )
        return validated_map

    raise HallucinationError("Seção 'skills' no patch deve ser uma lista ou mapeamento.")


def validate_cv_patch(
    profile: MasterProfile,
    patch: dict[str, Any],
    *,
    allowed_new_skills: Iterable[str] | None = None,
) -> ValidatedPatch:
    """Valida um cv_patch contra o MasterProfile rejeitando qualquer fato inventado."""
    if not isinstance(patch, dict):
        raise HallucinationError("O patch de currículo deve ser um mapeamento JSON/dict.")

    raw_allowed_from_patch = patch.get("allowed_new_skills", [])
    if raw_allowed_from_patch is None:
        raw_allowed_from_patch = []
    if not isinstance(raw_allowed_from_patch, list) or not all(
        isinstance(item, str) and item.strip() for item in raw_allowed_from_patch
    ):
        raise HallucinationError("'allowed_new_skills' deve ser uma lista de strings não vazias.")

    confirmed_new: list[str] = []
    seen_confirmed: set[str] = set()
    for skill in [*raw_allowed_from_patch, *(allowed_new_skills or [])]:
        clean = str(skill).strip()
        if clean and clean.lower() not in seen_confirmed:
            seen_confirmed.add(clean.lower())
            confirmed_new.append(clean)

    candidate_headline = _validate_candidate_section(profile, patch.get("candidate"))
    root_headline = _normalize_optional_text(patch.get("headline"), "headline")
    headline = root_headline if root_headline is not None else candidate_headline
    summary = _normalize_optional_text(patch.get("summary"), "summary")

    bullet_updates: dict[str, str] = {}
    experience_order = _validate_experiences(profile, patch.get("experiences"), bullet_updates)
    _validate_root_bullets(profile, patch.get("bullets"), bullet_updates)
    project_updates, project_order = _validate_projects(profile, patch.get("projects"))
    skills_override = _validate_skills(profile, patch.get("skills"), confirmed_new)

    return ValidatedPatch(
        headline=headline,
        summary=summary,
        bullet_updates=bullet_updates,
        experience_order=experience_order,
        project_updates=project_updates,
        project_order=project_order,
        skills_override=skills_override,
        allowed_new_skills=confirmed_new,
    )
