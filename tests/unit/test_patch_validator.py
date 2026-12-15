"""Testes unitários anti-alucinação para validação de cv_patch.json."""

from __future__ import annotations

from pathlib import Path

import pytest

from cv_copilot.resume import (
    HallucinationError,
    ValidatedPatch,
    load_master_profile,
    validate_cv_patch,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_PROFILE_PATH = REPO_ROOT / "profiles" / "master_profile.example.yaml"


@pytest.mark.unit
def test_validate_cv_patch_accepts_valid_reordering_and_bullet_rewrite() -> None:
    profile = load_master_profile(EXAMPLE_PROFILE_PATH)
    patch = {
        "headline": "Backend Python Developer | APIs REST & Automação",
        "summary": "Desenvolvedor Python focado em APIs REST, FastAPI, Docker e TDD.",
        "skills": {
            "languages": ["Python", "SQL"],
            "frameworks_tools": ["Docker", "FastAPI", "GitHub Actions", "pytest", "Git"],
        },
        "experiences": [
            {
                "id": "exp_01",
                "company": "Empresa Exemplo",
                "role": "Desenvolvedor(a) Python",
                "period": "2024 - Atual",
                "bullets": [
                    {
                        "id": "exp_01_b1",
                        "text": (
                            "Construção de APIs REST em Python com cobertura "
                            "automatizada em pytest."
                        ),
                    }
                ],
            }
        ],
    }

    validated = validate_cv_patch(profile, patch)

    assert isinstance(validated, ValidatedPatch)
    assert validated.headline == "Backend Python Developer | APIs REST & Automação"
    assert validated.summary == "Desenvolvedor Python focado em APIs REST, FastAPI, Docker e TDD."
    assert validated.bullet_updates["exp_01_b1"].startswith("Construção de APIs REST")
    assert validated.skills_override == {
        "languages": ["Python", "SQL"],
        "frameworks_tools": ["Docker", "FastAPI", "GitHub Actions", "pytest", "Git"],
    }


@pytest.mark.unit
def test_validate_cv_patch_accepts_empty_patch() -> None:
    profile = load_master_profile(EXAMPLE_PROFILE_PATH)

    validated = validate_cv_patch(profile, {})

    assert isinstance(validated, ValidatedPatch)
    assert validated.summary is None
    assert validated.bullet_updates == {}
    assert validated.skills_override is None


@pytest.mark.unit
def test_validate_cv_patch_rejects_nonexistent_experience_id() -> None:
    profile = load_master_profile(EXAMPLE_PROFILE_PATH)
    patch = {
        "experiences": [
            {
                "id": "exp_99",
                "company": "Empresa Inventada",
                "role": "Staff Engineer",
                "period": "2020 - 2024",
                "bullets": [],
            }
        ]
    }

    with pytest.raises(HallucinationError, match="exp_99"):
        validate_cv_patch(profile, patch)


@pytest.mark.unit
def test_validate_cv_patch_rejects_nonexistent_bullet_id() -> None:
    profile = load_master_profile(EXAMPLE_PROFILE_PATH)
    patch = {
        "experiences": [
            {
                "id": "exp_01",
                "bullets": [
                    {
                        "id": "exp_01_b99",
                        "text": "Bullet inventado que não existe no perfil-mestre.",
                    }
                ],
            }
        ]
    }

    with pytest.raises(HallucinationError, match="exp_01_b99"):
        validate_cv_patch(profile, patch)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("field", "tampered_value"),
    [
        ("company", "Big Tech Inventada"),
        ("role", "Principal Architect"),
        ("period", "2018 - Atual"),
    ],
)
def test_validate_cv_patch_rejects_modified_experience_immutable_fields(
    field: str,
    tampered_value: str,
) -> None:
    profile = load_master_profile(EXAMPLE_PROFILE_PATH)
    patch = {
        "experiences": [
            {
                "id": "exp_01",
                field: tampered_value,
            }
        ]
    }

    with pytest.raises(HallucinationError, match=field):
        validate_cv_patch(profile, patch)


@pytest.mark.unit
def test_validate_cv_patch_rejects_fabricated_skill_without_confirmation() -> None:
    profile = load_master_profile(EXAMPLE_PROFILE_PATH)
    patch = {
        "skills": {
            "languages": ["Python", "Rust"],
        }
    }

    with pytest.raises(HallucinationError, match="Rust"):
        validate_cv_patch(profile, patch)


@pytest.mark.unit
def test_validate_cv_patch_rejects_fabricated_skill_in_flat_list() -> None:
    profile = load_master_profile(EXAMPLE_PROFILE_PATH)
    patch = {
        "skills": ["Python", "FastAPI", "Rust"],
    }

    with pytest.raises(HallucinationError, match="Rust"):
        validate_cv_patch(profile, patch)


@pytest.mark.unit
def test_validate_cv_patch_accepts_new_skill_when_explicitly_allowed() -> None:
    profile = load_master_profile(EXAMPLE_PROFILE_PATH)
    patch = {
        "skills": {
            "languages": ["Python", "Rust"],
        },
        "allowed_new_skills": ["Rust"],
    }

    validated = validate_cv_patch(profile, patch)

    assert validated.skills_override == {"languages": ["Python", "Rust"]}
    assert validated.allowed_new_skills == ["Rust"]


@pytest.mark.unit
def test_validate_cv_patch_rejects_nonexistent_project_or_altered_project_name() -> None:
    profile = load_master_profile(EXAMPLE_PROFILE_PATH)

    with pytest.raises(HallucinationError, match="proj_99"):
        validate_cv_patch(profile, {"projects": [{"id": "proj_99", "description": "Falso"}]})

    with pytest.raises(HallucinationError, match="name"):
        validate_cv_patch(
            profile,
            {"projects": [{"id": "proj_01", "name": "Outro Nome", "description": "Descrição"}]},
        )


@pytest.mark.unit
def test_validate_cv_patch_rejects_altered_candidate_full_name() -> None:
    profile = load_master_profile(EXAMPLE_PROFILE_PATH)
    patch = {
        "candidate": {
            "full_name": "Outro Candidato",
        }
    }

    with pytest.raises(HallucinationError, match="full_name"):
        validate_cv_patch(profile, patch)
