"""Testes unitários para dicionário de sinônimos e cálculo lexical de Score ATS."""

from __future__ import annotations

from pathlib import Path

import pytest

from cv_copilot.resume import (
    AtsReport,
    calculate_ats_score,
    load_master_profile,
    load_synonyms,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SYNONYMS_PATH = REPO_ROOT / "config" / "synonyms.yaml"
EXAMPLE_PROFILE_PATH = REPO_ROOT / "profiles" / "master_profile.example.yaml"


@pytest.mark.unit
def test_load_synonyms_parses_config_groups() -> None:
    synonyms = load_synonyms(SYNONYMS_PATH)

    assert "postgresql" in synonyms
    assert {"postgres", "psql"}.issubset(synonyms["postgresql"])
    assert "rest api" in synonyms
    assert {"api rest", "restful", "apis rest"}.issubset(synonyms["rest api"])
    assert "ci/cd" in synonyms
    assert "github actions" in synonyms["ci/cd"]


@pytest.mark.unit
def test_load_synonyms_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_synonyms(tmp_path / "nao_existe.yaml")


@pytest.mark.unit
def test_calculate_ats_score_matches_postgres_and_restful_via_synonyms() -> None:
    synonyms = load_synonyms(SYNONYMS_PATH)
    profile_text = "Desenvolvedor Python com experiência em PostgreSQL, REST API, Docker e FastAPI."
    job_text = "Buscamos pessoa desenvolvedora com domínio em Python, Postgres, RESTful e Docker."

    report = calculate_ats_score(profile_text, job_text, synonyms)

    assert isinstance(report, AtsReport)
    assert "postgresql" in report.matched_keywords
    assert "rest api" in report.matched_keywords
    assert "python" in report.matched_keywords
    assert "docker" in report.matched_keywords
    assert report.synonym_hits["postgres"] == "postgresql"
    assert report.synonym_hits["restful"] == "rest api"
    assert report.score >= 80


@pytest.mark.unit
def test_calculate_ats_score_with_master_profile_detects_missing_keywords() -> None:
    profile = load_master_profile(EXAMPLE_PROFILE_PATH)
    synonyms = load_synonyms(SYNONYMS_PATH)
    job_text = (
        "Vaga Backend Python. Requisitos: Python, FastAPI, RESTful, "
        "CI/CD, Docker, Postgres e Kubernetes."
    )

    report = calculate_ats_score(profile, job_text, synonyms)

    assert "python" in report.matched_keywords
    assert "fastapi" in report.matched_keywords
    assert "rest api" in report.matched_keywords
    assert "ci/cd" in report.matched_keywords
    assert "docker" in report.matched_keywords
    assert "postgresql" in report.missing_keywords
    assert "kubernetes" in report.missing_keywords
    assert 0 < report.score < 100


@pytest.mark.unit
def test_calculate_ats_score_is_deterministic_and_reproducible() -> None:
    profile = load_master_profile(EXAMPLE_PROFILE_PATH)
    synonyms = load_synonyms(SYNONYMS_PATH)
    job_text = "Python, RESTful, GitHub Actions, Docker, Postgres, Redis, FastAPI."

    report_a = calculate_ats_score(profile, job_text, synonyms)
    report_b = calculate_ats_score(profile, job_text, synonyms)

    assert report_a == report_b
    assert report_a.matched_keywords == sorted(report_a.matched_keywords)
    assert report_a.missing_keywords == sorted(report_a.missing_keywords)


@pytest.mark.unit
def test_calculate_ats_score_handles_empty_job_text() -> None:
    synonyms = load_synonyms(SYNONYMS_PATH)

    report = calculate_ats_score("Python FastAPI Docker", "   ", synonyms)

    assert report == AtsReport(
        score=0,
        matched_keywords=[],
        missing_keywords=[],
        synonym_hits={},
    )
