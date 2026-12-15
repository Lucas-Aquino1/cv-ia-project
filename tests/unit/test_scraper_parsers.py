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


@pytest.mark.unit
def test_parse_plain_html_fallback_extracts_clean_pt_br_job() -> None:
    """Extrai vaga sem JSON-LD via OpenGraph + <main>/<article>, limpando nav e footer."""
    html = (FIXTURES_DIR / "plain_job.html").read_text(encoding="utf-8")
    url = "https://careers.technova.example.com/vagas/python-senior"

    snapshot = parse_job_html(html, url)

    assert snapshot.outcome == ScrapeOutcome.OK
    assert snapshot.extraction_method == "html_fallback"
    assert snapshot.empresa == "TechNova"
    assert snapshot.cargo == "Pessoa Desenvolvedora Python Sênior"
    assert snapshot.plataforma == "Site próprio"
    assert snapshot.idioma == "pt-BR"
    assert snapshot.modelo_trabalho == "Remoto"
    assert snapshot.localidade == "São Paulo, SP"
    assert "Requisitos obrigatórios" in snapshot.description_text
    assert "FastAPI ou Django" in snapshot.description_text
    assert "Todos os direitos reservados" not in snapshot.description_text
    assert "Todas as vagas" not in snapshot.description_text


@pytest.mark.unit
def test_parse_plain_html_fallback_detects_english_without_html_lang() -> None:
    """Detecta idioma inglês via stopwords mesmo sem atributo lang na tag html."""
    html = """
    <html>
    <head>
      <title>Platform Engineer | Northstar</title>
      <meta property="og:site_name" content="Northstar">
    </head>
    <body>
      <main>
        <h1>Platform Engineer</h1>
        <p>Join our engineering team to build reliable cloud infrastructure with Python,
        Terraform, and Kubernetes. This is a hybrid role based in Austin.</p>
      </main>
    </body>
    </html>
    """
    snapshot = parse_job_html(html, "https://jobs.lever.co/northstar/platform-engineer")

    assert snapshot.outcome == ScrapeOutcome.OK
    assert snapshot.extraction_method == "html_fallback"
    assert snapshot.plataforma == "Lever"
    assert snapshot.empresa == "Northstar"
    assert snapshot.cargo == "Platform Engineer"
    assert snapshot.idioma == "en"
    assert snapshot.modelo_trabalho == "Híbrido"


@pytest.mark.unit
def test_parse_closed_job_fixture_returns_closed_outcome() -> None:
    """Classifica página com aviso de vaga encerrada como ScrapeOutcome.CLOSED."""
    html = (FIXTURES_DIR / "closed_job.html").read_text(encoding="utf-8")

    snapshot = parse_job_html(html, "https://careers.example.com/jobs/12345")

    assert snapshot.outcome == ScrapeOutcome.CLOSED
    assert snapshot.extraction_method == "none"
    assert snapshot.raw_metadata.get("reason") == "closed_phrase_detected"


@pytest.mark.unit
@pytest.mark.parametrize(
    "body_text",
    [
        "Atenção: esta vaga encerrada não recebe mais currículos.",
        "Desculpe, esta vaga não está mais disponível no portal.",
        "As inscrições encerradas impedem novas candidaturas.",
        "Sorry, this position has been filled.",
        "This job has expired and is no longer available.",
    ],
)
def test_parse_closed_phrases_pt_and_en_return_closed(body_text: str) -> None:
    """Reconhece expressões determinísticas de vaga encerrada em PT-BR e EN."""
    html = f"<html><body><main><p>{body_text}</p></main></body></html>"

    snapshot = parse_job_html(html, "https://empresa.gupy.io/jobs/777")

    assert snapshot.outcome == ScrapeOutcome.CLOSED


@pytest.mark.unit
def test_parse_login_wall_fixture_returns_manual_action_required() -> None:
    """Detecta barreira de login sem tentar burlar e retorna MANUAL_ACTION_REQUIRED."""
    html = (FIXTURES_DIR / "login_wall.html").read_text(encoding="utf-8")

    snapshot = parse_job_html(html, "https://www.linkedin.com/jobs/view/999999/")

    assert snapshot.outcome == ScrapeOutcome.MANUAL_ACTION_REQUIRED
    assert snapshot.plataforma == "LinkedIn"
    assert snapshot.extraction_method == "none"
    assert snapshot.raw_metadata.get("reason") == "login_or_captcha_wall"


@pytest.mark.unit
@pytest.mark.parametrize(
    "wall_html",
    [
        "<html><head><title>Just a moment...</title></head>"
        "<body><p>Verify you are human before continuing to this site.</p></body></html>",
        "<html><head><title>Attention Required! | Cloudflare</title></head>"
        "<body><p>Checking your browser before accessing the website.</p></body></html>",
        "<html><body><main><h1>Faça login para continuar</h1>"
        "<p>Entre para se candidatar a esta oportunidade.</p></main></body></html>",
    ],
)
def test_parse_captcha_and_auth_walls_return_manual_action_required(wall_html: str) -> None:
    """Sinaliza CAPTCHA, verificação anti-bot e login obrigatório como ação manual."""
    snapshot = parse_job_html(wall_html, "https://careers.example.com/jobs/42")

    assert snapshot.outcome == ScrapeOutcome.MANUAL_ACTION_REQUIRED


@pytest.mark.unit
@pytest.mark.parametrize(
    "spa_html",
    [
        '<html><head><title>Careers</title></head><body><div id="root"></div>'
        '<script src="/app.js"></script></body></html>',
        "<html><body><noscript>You need to enable JavaScript to run this app.</noscript>"
        '<div id="__next"></div></body></html>',
    ],
)
def test_parse_empty_spa_shell_returns_needs_browser(spa_html: str) -> None:
    """Detecta shells SPA vazios sem conteúdo visível como NEEDS_BROWSER."""
    snapshot = parse_job_html(spa_html, "https://acme.wd5.myworkdayjobs.com/en-US/jobs/1")

    assert snapshot.outcome == ScrapeOutcome.NEEDS_BROWSER
    assert snapshot.plataforma == "Workday"
    assert snapshot.extraction_method == "none"
