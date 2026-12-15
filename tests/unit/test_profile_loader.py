"""Testes unitários para carregamento e validação do perfil-mestre."""

from __future__ import annotations

from pathlib import Path

import pytest

from cv_copilot.resume import (
    BulletItem,
    CandidateInfo,
    ExperienceItem,
    MasterProfile,
    ProjectItem,
    SkillsSection,
    load_master_profile,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_PROFILE_PATH = REPO_ROOT / "profiles" / "master_profile.example.yaml"


@pytest.mark.unit
def test_load_example_master_profile_succeeds() -> None:
    profile = load_master_profile(EXAMPLE_PROFILE_PATH)

    assert isinstance(profile, MasterProfile)
    assert profile.version == 1
    assert profile.language == "pt-BR"

    assert isinstance(profile.candidate, CandidateInfo)
    assert profile.candidate.full_name == "Pessoa Exemplo"
    assert profile.candidate.headline == "Desenvolvedor(a) Backend Python"
    assert profile.candidate.email == "exemplo@email.com"

    assert "Python" in profile.summary_base
    assert len(profile.experiences) == 1
    exp = profile.experiences[0]
    assert isinstance(exp, ExperienceItem)
    assert exp.id == "exp_01"
    assert exp.company == "Empresa Exemplo"
    assert exp.role == "Desenvolvedor(a) Python"
    assert exp.period == "2024 - Atual"
    assert len(exp.bullets) == 1
    assert isinstance(exp.bullets[0], BulletItem)
    assert exp.bullets[0].id == "exp_01_b1"
    assert "pytest" in exp.bullets[0].tags

    assert len(profile.projects) == 1
    assert isinstance(profile.projects[0], ProjectItem)
    assert profile.projects[0].id == "proj_01"

    assert isinstance(profile.skills, SkillsSection)
    assert "Python" in profile.skills.languages
    assert "FastAPI" in profile.skills.frameworks_tools
    assert "Português (Nativo)" in profile.skills.languages_spoken


@pytest.mark.unit
def test_load_master_profile_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_master_profile(tmp_path / "inexistente.yaml")


@pytest.mark.unit
def test_load_master_profile_rejects_missing_required_sections(tmp_path: Path) -> None:
    invalid_yaml = tmp_path / "invalid.yaml"
    invalid_yaml.write_text(
        "version: 1\ncandidate:\n  full_name: 'Ana'\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="summary_base|headline|experiences|skills"):
        load_master_profile(invalid_yaml)


@pytest.mark.unit
def test_load_master_profile_rejects_experience_without_id_or_duplicate_bullet_id(
    tmp_path: Path,
) -> None:
    duplicate_bullet_yaml = tmp_path / "dup_bullet.yaml"
    duplicate_bullet_yaml.write_text(
        """
version: 1
language: "pt-BR"
candidate:
  full_name: "Pessoa Teste"
  headline: "Engenheiro de Software"
summary_base: "Resumo base."
experiences:
  - id: "exp_01"
    company: "Acme"
    role: "Dev"
    period: "2023 - 2024"
    bullets:
      - id: "b1"
        text: "Primeiro bullet."
        tags: ["python"]
      - id: "b1"
        text: "Segundo bullet com mesmo id."
        tags: ["sql"]
skills:
  languages: ["Python"]
  frameworks_tools: ["pytest"]
""",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="duplicad|duplicate"):
        load_master_profile(duplicate_bullet_yaml)


@pytest.mark.unit
def test_load_master_profile_rejects_bullet_with_invalid_tags(tmp_path: Path) -> None:
    bad_tags_yaml = tmp_path / "bad_tags.yaml"
    bad_tags_yaml.write_text(
        """
version: 1
language: "pt-BR"
candidate:
  full_name: "Pessoa Teste"
  headline: "Engenheiro de Software"
summary_base: "Resumo base."
experiences:
  - id: "exp_01"
    company: "Acme"
    role: "Dev"
    period: "2023 - 2024"
    bullets:
      - id: "exp_01_b1"
        text: "Bullet sem lista de tags."
        tags: "python"
skills:
  languages: ["Python"]
""",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="tags"):
        load_master_profile(bad_tags_yaml)
