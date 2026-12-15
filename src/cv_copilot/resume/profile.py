"""Modelos e carregador determinístico do perfil-mestre (master_profile.yaml)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


def dedupe_preserve_order(items: Iterable[str]) -> list[str]:
    """Remove duplicatas case-insensitive preservando a ordem de aparição."""
    seen: set[str] = set()
    result: list[str] = []
    for raw in items:
        clean = raw.strip()
        key = clean.lower()
        if clean and key not in seen:
            seen.add(key)
            result.append(clean)
    return result


@dataclass(frozen=True)
class CandidateInfo:
    """Dados de identificação e contato do candidato."""

    full_name: str
    headline: str
    location: str = ""
    email: str = ""
    linkedin: str = ""
    github: str = ""
    phone: str = ""
    website: str = ""


@dataclass(frozen=True)
class BulletItem:
    """Conquista atomizada de uma experiência profissional."""

    id: str
    text: str
    tags: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ExperienceItem:
    """Experiência profissional registrada no perfil-mestre."""

    id: str
    company: str
    role: str
    period: str
    bullets: list[BulletItem] = field(default_factory=list)


@dataclass(frozen=True)
class ProjectItem:
    """Projeto relevante listado no perfil-mestre."""

    id: str
    name: str
    description: str
    tags: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class SkillsSection:
    """Habilidades agrupadas por categoria."""

    languages: list[str] = field(default_factory=list)
    frameworks_tools: list[str] = field(default_factory=list)
    languages_spoken: list[str] = field(default_factory=list)
    other: list[str] = field(default_factory=list)
    extra: dict[str, list[str]] = field(default_factory=dict)

    def all_skills(self, *, include_spoken: bool = False) -> list[str]:
        """Retorna todas as habilidades em ordem determinística sem duplicatas."""
        buckets: list[list[str]] = [self.languages, self.frameworks_tools, self.other]
        for category in sorted(self.extra):
            buckets.append(self.extra[category])
        if include_spoken:
            buckets.append(self.languages_spoken)

        return dedupe_preserve_order(item for items in buckets for item in items)


@dataclass(frozen=True)
class MasterProfile:
    """Representação validada do perfil-mestre do candidato."""

    version: int
    language: str
    candidate: CandidateInfo
    summary_base: str
    experiences: list[ExperienceItem]
    projects: list[ProjectItem] = field(default_factory=list)
    skills: SkillsSection = field(default_factory=SkillsSection)

    def to_searchable_text(self) -> str:
        """Agrega todo o conteúdo textual relevante do perfil para matching ATS."""
        parts: list[str] = [
            self.candidate.headline,
            self.summary_base,
        ]
        for exp in self.experiences:
            parts.append(exp.role)
            for bullet in exp.bullets:
                parts.append(bullet.text)
                parts.extend(bullet.tags)
        for project in self.projects:
            parts.append(project.name)
            parts.append(project.description)
            parts.extend(project.tags)
        parts.extend(self.skills.all_skills(include_spoken=True))
        return "\n".join(part for part in parts if part)

    def declared_skill_terms(self) -> set[str]:
        """Retorna o conjunto normalizado de skills e tags declaradas no perfil."""
        terms: set[str] = {
            skill.strip().lower() for skill in self.skills.all_skills(include_spoken=True)
        }
        for exp in self.experiences:
            for bullet in exp.bullets:
                terms.update(tag.strip().lower() for tag in bullet.tags if tag.strip())
        for project in self.projects:
            terms.update(tag.strip().lower() for tag in project.tags if tag.strip())
        return terms


def _require_non_empty_str(data: dict[str, Any], key: str, context: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Campo obrigatório '{key}' ausente ou inválido em {context}.")
    return value.strip()


def _optional_str(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"Campo '{key}' deve ser texto.")
    return value.strip()


def _require_str_list(value: Any, context: str) -> list[str]:
    if not isinstance(value, list) or not all(
        isinstance(item, str) and item.strip() for item in value
    ):
        raise ValueError(f"Campo '{context}' deve ser uma lista de strings não vazias.")
    return [item.strip() for item in value]


def _parse_candidate(raw: Any) -> CandidateInfo:
    if not isinstance(raw, dict):
        raise ValueError("Seção obrigatória 'candidate' deve ser um mapeamento.")
    return CandidateInfo(
        full_name=_require_non_empty_str(raw, "full_name", "candidate"),
        headline=_require_non_empty_str(raw, "headline", "candidate"),
        location=_optional_str(raw, "location"),
        email=_optional_str(raw, "email"),
        linkedin=_optional_str(raw, "linkedin"),
        github=_optional_str(raw, "github"),
        phone=_optional_str(raw, "phone"),
        website=_optional_str(raw, "website"),
    )


def _parse_experiences(raw: Any) -> list[ExperienceItem]:
    if not isinstance(raw, list) or not raw:
        raise ValueError("Seção obrigatória 'experiences' deve ser uma lista não vazia.")

    experiences: list[ExperienceItem] = []
    seen_exp_ids: set[str] = set()
    seen_bullet_ids: set[str] = set()

    for idx, item in enumerate(raw):
        ctx = f"experiences[{idx}]"
        if not isinstance(item, dict):
            raise ValueError(f"Item {ctx} deve ser um mapeamento.")

        exp_id = _require_non_empty_str(item, "id", ctx)
        if exp_id in seen_exp_ids:
            raise ValueError(f"ID de experiência duplicado: '{exp_id}'.")
        seen_exp_ids.add(exp_id)

        company = _require_non_empty_str(item, "company", ctx)
        role = _require_non_empty_str(item, "role", ctx)
        period = _require_non_empty_str(item, "period", ctx)

        raw_bullets = item.get("bullets")
        if not isinstance(raw_bullets, list) or not raw_bullets:
            raise ValueError(f"Campo 'bullets' em {ctx} deve ser uma lista não vazia.")

        bullets: list[BulletItem] = []
        for b_idx, raw_bullet in enumerate(raw_bullets):
            b_ctx = f"{ctx}.bullets[{b_idx}]"
            if not isinstance(raw_bullet, dict):
                raise ValueError(f"Item {b_ctx} deve ser um mapeamento.")

            bullet_id = _require_non_empty_str(raw_bullet, "id", b_ctx)
            if bullet_id in seen_bullet_ids:
                raise ValueError(f"ID de bullet duplicado: '{bullet_id}'.")
            seen_bullet_ids.add(bullet_id)

            text = _require_non_empty_str(raw_bullet, "text", b_ctx)
            raw_tags = raw_bullet.get("tags")
            if raw_tags is None:
                raise ValueError(f"Campo obrigatório 'tags' ausente em {b_ctx}.")
            tags = _require_str_list(raw_tags, f"{b_ctx}.tags")
            bullets.append(BulletItem(id=bullet_id, text=text, tags=tags))

        experiences.append(
            ExperienceItem(
                id=exp_id,
                company=company,
                role=role,
                period=period,
                bullets=bullets,
            )
        )

    return experiences


def _parse_projects(raw: Any) -> list[ProjectItem]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("Seção 'projects' deve ser uma lista.")

    projects: list[ProjectItem] = []
    seen_ids: set[str] = set()
    for idx, item in enumerate(raw):
        ctx = f"projects[{idx}]"
        if not isinstance(item, dict):
            raise ValueError(f"Item {ctx} deve ser um mapeamento.")
        proj_id = _require_non_empty_str(item, "id", ctx)
        if proj_id in seen_ids:
            raise ValueError(f"ID de projeto duplicado: '{proj_id}'.")
        seen_ids.add(proj_id)
        name = _require_non_empty_str(item, "name", ctx)
        description = _require_non_empty_str(item, "description", ctx)
        raw_tags = item.get("tags", [])
        tags = _require_str_list(raw_tags, f"{ctx}.tags") if raw_tags else []
        projects.append(ProjectItem(id=proj_id, name=name, description=description, tags=tags))
    return projects


def _parse_skills(raw: Any) -> SkillsSection:
    if not isinstance(raw, dict):
        raise ValueError("Seção obrigatória 'skills' deve ser um mapeamento.")

    known_keys = {"languages", "frameworks_tools", "languages_spoken", "other"}
    parsed: dict[str, list[str]] = {}
    extra: dict[str, list[str]] = {}

    for key, value in raw.items():
        if not isinstance(key, str):
            raise ValueError("Chaves da seção 'skills' devem ser texto.")
        items = _require_str_list(value, f"skills.{key}") if value else []
        if key in known_keys:
            parsed[key] = items
        else:
            extra[key] = items

    section = SkillsSection(
        languages=parsed.get("languages", []),
        frameworks_tools=parsed.get("frameworks_tools", []),
        languages_spoken=parsed.get("languages_spoken", []),
        other=parsed.get("other", []),
        extra=extra,
    )
    if not section.all_skills(include_spoken=True):
        raise ValueError("Seção 'skills' deve declarar ao menos uma habilidade.")
    return section


def load_master_profile(path: Path) -> MasterProfile:
    """Carrega e valida um arquivo YAML de perfil-mestre."""
    profile_path = Path(path)
    if not profile_path.exists():
        raise FileNotFoundError(f"Perfil-mestre não encontrado: {profile_path}")

    raw = yaml.safe_load(profile_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("Arquivo de perfil-mestre deve conter um mapeamento YAML na raiz.")

    version = raw.get("version", 1)
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise ValueError("Campo 'version' deve ser um inteiro positivo.")

    language = _optional_str(raw, "language") or "pt-BR"
    candidate = _parse_candidate(raw.get("candidate"))
    summary_base = _require_non_empty_str(raw, "summary_base", "raiz")
    experiences = _parse_experiences(raw.get("experiences"))
    projects = _parse_projects(raw.get("projects"))
    skills = _parse_skills(raw.get("skills"))

    return MasterProfile(
        version=version,
        language=language,
        candidate=candidate,
        summary_base=summary_base,
        experiences=experiences,
        projects=projects,
        skills=skills,
    )
