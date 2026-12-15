"""Testes unitários para o parser determinístico de vagas (JSON-LD, plataforma e idioma)."""

from __future__ import annotations

from pathlib import Path

import pytest

from cv_copilot.scraper import (
    JobSnapshot,
    ScrapeOutcome,
    detect_language,
    detect_platform,
    parse_job_html,
)

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "jobs"


@pytest.mark.unit
def test_parse_greenhouse_jsonld_extracts_structured_fields() -> None:
    """Extrai dados estruturados completos de uma vaga Greenhouse com JSON-LD JobPosting."""
    html = (FIXTURES_DIR / "greenhouse_jsonld.html").read_text(encoding="utf-8")
    url = "https://boards.greenhouse.io/acmecloud/jobs/4123456"

    snapshot = parse_job_html(html, url)

    assert isinstance(snapshot, JobSnapshot)
    assert snapshot.outcome == ScrapeOutcome.OK
    assert snapshot.url == url
    assert snapshot.final_url == url
    assert snapshot.empresa == "Acme Cloud"
    assert snapshot.cargo == "Senior Backend Engineer (Python)"
    assert snapshot.plataforma == "Greenhouse"
    assert snapshot.modelo_trabalho == "Remoto"
    assert snapshot.localidade == "São Paulo, SP, BR"
    assert snapshot.idioma == "en"
    assert snapshot.extraction_method == "json_ld"
    assert "Senior Backend Engineer" in snapshot.description_text
    assert "PostgreSQL & Redis" in snapshot.description_text
    assert "<p>" not in snapshot.description_text
    assert "<strong>" not in snapshot.description_text
    assert "<ul>" not in snapshot.description_text
    assert snapshot.raw_metadata["employment_type"] == "FULL_TIME"
    assert snapshot.raw_metadata["date_posted"] == "2026-12-01"


@pytest.mark.unit
def test_parse_jsonld_supports_graph_and_list_types() -> None:
    """Suporta blocos JSON-LD com `@graph` e `@type` em formato de lista."""
    description_html = (
        "<p>Você atuará no desenvolvimento de pipelines de dados para a equipe de analytics "
        "com Python e SQL.</p><p>Modelo híbrido em Curitiba com ótimos benefícios.</p>"
    )
    html = f"""
    <html lang="pt-BR">
    <head>
      <script type="application/ld+json">
      {{
        "@context": "https://schema.org",
        "@graph": [
          {{"@type": "WebPage", "name": "Carreiras"}},
          {{
            "@type": ["JobPosting"],
            "title": "Engenheiro de Dados Pleno",
            "hiringOrganization": {{"name": "Dados Brasil Ltda"}},
            "jobLocation": [
              {{
                "@type": "Place",
                "address": {{
                  "addressLocality": "Curitiba",
                  "addressRegion": "PR",
                  "addressCountry": "Brasil"
                }}
              }}
            ],
            "description": "{description_html}"
          }}
        ]
      }}
      </script>
    </head>
    <body><main><h1>Engenheiro de Dados Pleno</h1></main></body>
    </html>
    """
    url = "https://dadosbrasil.gupy.io/jobs/998877"

    snapshot = parse_job_html(html, url)

    assert snapshot.outcome == ScrapeOutcome.OK
    assert snapshot.extraction_method == "json_ld"
    assert snapshot.empresa == "Dados Brasil Ltda"
    assert snapshot.cargo == "Engenheiro de Dados Pleno"
    assert snapshot.plataforma == "Gupy"
    assert snapshot.localidade == "Curitiba, PR, Brasil"
    assert snapshot.modelo_trabalho == "Híbrido"
    assert snapshot.idioma == "pt-BR"


@pytest.mark.unit
@pytest.mark.parametrize(
    ("url", "expected_platform"),
    [
        ("https://boards.greenhouse.io/acme/jobs/123", "Greenhouse"),
        ("https://job-boards.greenhouse.io/acme/jobs/456", "Greenhouse"),
        ("https://jobs.lever.co/acme/abc-123", "Lever"),
        ("https://empresa.gupy.io/jobs/12345", "Gupy"),
        ("https://www.linkedin.com/jobs/view/3987654321/", "LinkedIn"),
        ("https://acme.wd5.myworkdayjobs.com/en-US/Careers/job/Dev_R123", "Workday"),
        ("https://jobs.ashbyhq.com/acme/1111-2222", "Ashby"),
        ("https://careers.acme-company.com/openings/python-dev", "Site próprio"),
    ],
)
def test_detect_platform_identifies_known_ats(url: str, expected_platform: str) -> None:
    """Identifica corretamente plataformas ATS conhecidas e usa fallback para site próprio."""
    assert detect_platform(url) == expected_platform


@pytest.mark.unit
@pytest.mark.parametrize(
    ("text", "expected_lang"),
    [
        (
            "Estamos buscando uma pessoa desenvolvedora Python com experiência em APIs "
            "e bancos de dados para atuar com a nossa equipe de engenharia.",
            "pt-BR",
        ),
        (
            "We are hiring a Software Engineer with strong experience in Python, distributed "
            "systems, and cloud infrastructure to join our engineering team.",
            "en",
        ),
    ],
)
def test_detect_language_distinguishes_pt_br_and_en(text: str, expected_lang: str) -> None:
    """Classifica determinísticamente descrições em pt-BR ou en via heurística lexical."""
    assert detect_language(text) == expected_lang
