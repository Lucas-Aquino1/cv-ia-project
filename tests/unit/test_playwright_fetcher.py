"""Testes unitários offline do fetcher Playwright com perfil persistente."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from cv_copilot.scraper.models import ScrapeOutcome
from cv_copilot.scraper.playwright_fetcher import fetch_job_with_playwright

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "jobs"


@dataclass
class FakePage:
    """Página Playwright falsa para testes 100% offline sem binário de navegador."""

    html: str = ""
    final_url: str | None = None
    goto_error: Exception | None = None
    url: str = "about:blank"
    goto_calls: list[dict[str, Any]] = field(default_factory=list)
    content_called: int = 0
    interaction_calls: list[str] = field(default_factory=list)

    def goto(
        self,
        url: str,
        *,
        wait_until: str = "load",
        timeout: int | None = None,
    ) -> None:
        self.goto_calls.append({"url": url, "wait_until": wait_until, "timeout": timeout})
        if self.goto_error is not None:
            raise self.goto_error
        self.url = self.final_url or url

    def content(self) -> str:
        self.content_called += 1
        return self.html

    def click(self, selector: str) -> None:
        self.interaction_calls.append(f"click:{selector}")
        raise AssertionError("O fetcher nunca deve tentar clicar ou interagir com a página.")


class FakeContext:
    """Contexto persistente Playwright falso com rastreamento de abertura e fechamento."""

    def __init__(self, page: FakePage, *, pre_existing_page: bool = True) -> None:
        self._page = page
        self.pages: list[FakePage] = [page] if pre_existing_page else []
        self.new_page_calls = 0
        self.closed = False

    def new_page(self) -> FakePage:
        self.new_page_calls += 1
        self.pages.append(self._page)
        return self._page

    def close(self) -> None:
        self.closed = True


class FakeChromium:
    """Launcher Chromium falso para capturar argumentos de perfil persistente."""

    def __init__(
        self,
        context: FakeContext | None = None,
        *,
        launch_error: Exception | None = None,
    ) -> None:
        self._context = context
        self._launch_error = launch_error
        self.launch_calls: list[dict[str, Any]] = []

    def launch_persistent_context(
        self,
        *,
        user_data_dir: str,
        headless: bool = True,
        **kwargs: Any,
    ) -> FakeContext:
        self.launch_calls.append({"user_data_dir": user_data_dir, "headless": headless, **kwargs})
        if self._launch_error is not None:
            raise self._launch_error
        assert self._context is not None
        return self._context


class FakePlaywright:
    """Instância falsa retornada pelo context manager sync_playwright()."""

    def __init__(self, chromium: FakeChromium) -> None:
        self.chromium = chromium
        self.entered = False
        self.exited = False

    def __enter__(self) -> FakePlaywright:
        self.entered = True
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.exited = True


def _build_factory(
    page: FakePage | None = None,
    *,
    pre_existing_page: bool = True,
    launch_error: Exception | None = None,
) -> tuple[FakePlaywright, FakeChromium, FakeContext | None]:
    context = FakeContext(page, pre_existing_page=pre_existing_page) if page is not None else None
    chromium = FakeChromium(context, launch_error=launch_error)
    pw = FakePlaywright(chromium)
    return pw, chromium, context


@pytest.mark.unit
def test_fetch_creates_profile_dir_uses_persistent_context_and_closes(tmp_path: Path) -> None:
    """Cria user_data_dir, abre perfil persistente com headless configurado e fecha contexto."""
    fixture_html = (FIXTURES_DIR / "greenhouse_jsonld.html").read_text(encoding="utf-8")
    url = "https://boards.greenhouse.io/acmecloud/jobs/4123456"
    profile_dir = tmp_path / "browser-profiles" / "default"
    page = FakePage(html=fixture_html)
    pw, chromium, context = _build_factory(page, pre_existing_page=True)

    snapshot = fetch_job_with_playwright(
        url=url,
        user_data_dir=profile_dir,
        headless=False,
        timeout_ms=15_000,
        playwright_factory=lambda: pw,
    )

    assert profile_dir.is_dir()
    assert pw.entered is True
    assert pw.exited is True
    assert context is not None and context.closed is True
    assert context.new_page_calls == 0
    assert chromium.launch_calls == [{"user_data_dir": str(profile_dir), "headless": False}]
    assert page.goto_calls == [{"url": url, "wait_until": "domcontentloaded", "timeout": 15_000}]
    assert snapshot.outcome == ScrapeOutcome.OK
    assert snapshot.extraction_method == "json_ld"
    assert snapshot.cargo == "Senior Backend Engineer (Python)"
    assert snapshot.empresa == "Acme Cloud"
    assert snapshot.raw_metadata["fetched_via"] == "playwright"


@pytest.mark.unit
def test_fetch_creates_new_page_when_context_has_no_open_pages(tmp_path: Path) -> None:
    """Abre nova aba via context.new_page() quando o contexto persistente inicia sem páginas."""
    spa_html = """<!DOCTYPE html>
    <html lang="pt-BR">
    <head>
      <title>Pessoa Desenvolvedora Python Pleno - FinTech Brasil</title>
      <meta property="og:site_name" content="FinTech Brasil">
    </head>
    <body>
      <div id="root">
        <main>
          <h1>Pessoa Desenvolvedora Python Pleno</h1>
          <p>Modelo de trabalho: Híbrido em São Paulo, SP.</p>
          <p>Estamos buscando uma pessoa desenvolvedora Python com experiência em APIs REST,
          FastAPI, PostgreSQL, testes automatizados com pytest e arquitetura limpa.</p>
        </main>
      </div>
    </body>
    </html>"""
    original_url = "https://fintechbr.gupy.io/jobs/7654321"
    canonical_url = "https://fintechbr.gupy.io/jobs/7654321?jobBoardSource=gupy_public_page"
    page = FakePage(html=spa_html, final_url=canonical_url)
    pw, _chromium, context = _build_factory(page, pre_existing_page=False)

    snapshot = fetch_job_with_playwright(
        url=original_url,
        user_data_dir=tmp_path / "profile",
        playwright_factory=lambda: pw,
    )

    assert context is not None
    assert context.new_page_calls == 1
    assert context.closed is True
    assert snapshot.outcome == ScrapeOutcome.OK
    assert snapshot.url == original_url
    assert snapshot.final_url == canonical_url
    assert snapshot.plataforma == "Gupy"
    assert snapshot.empresa == "FinTech Brasil"
    assert snapshot.cargo == "Pessoa Desenvolvedora Python Pleno"
    assert snapshot.modelo_trabalho == "Híbrido"
    assert snapshot.idioma == "pt-BR"
    assert snapshot.extraction_method == "html_fallback"
    assert snapshot.raw_metadata["fetched_via"] == "playwright"


@pytest.mark.unit
def test_fetch_does_not_false_positive_on_author_slug_in_job_url(tmp_path: Path) -> None:
    """URL legítima de vaga com 'author' no slug não aciona bloqueio de '/auth'."""
    fixture_html = (FIXTURES_DIR / "plain_job.html").read_text(encoding="utf-8")
    url = "https://acme.wd1.myworkdayjobs.com/en-US/careers/job/author-relations-123"
    page = FakePage(html=fixture_html)
    pw, _chromium, context = _build_factory(page)

    snapshot = fetch_job_with_playwright(
        url=url,
        user_data_dir=tmp_path / "profile",
        playwright_factory=lambda: pw,
    )

    assert context is not None and context.closed is True
    assert snapshot.outcome == ScrapeOutcome.OK
    assert snapshot.plataforma == "Workday"
    assert snapshot.raw_metadata["fetched_via"] == "playwright"


@pytest.mark.unit
@pytest.mark.parametrize(
    "redirect_url",
    [
        "https://www.linkedin.com/login?fromSignIn=true",
        "https://portal.example.com/signin?next=/jobs/42",
        "https://portal.example.com/sign-in",
        "https://portal.example.com/auth/oauth2/authorize",
        "https://www.linkedin.com/checkpoint/challenge/AgH12345",
        "https://accounts.google.com/o/oauth2/v2/auth?client_id=123",
    ],
)
def test_fetch_aborts_immediately_on_login_redirect(
    tmp_path: Path,
    redirect_url: str,
) -> None:
    """Redirecionamento para tela de login aborta imediatamente sem tentar autenticar."""
    original_url = "https://www.linkedin.com/jobs/view/987654321/"
    page = FakePage(
        html="<html><body><h1>Login</h1></body></html>",
        final_url=redirect_url,
    )
    pw, _chromium, context = _build_factory(page)

    snapshot = fetch_job_with_playwright(
        url=original_url,
        user_data_dir=tmp_path / "profile",
        playwright_factory=lambda: pw,
    )

    assert context is not None and context.closed is True
    assert page.content_called == 0
    assert page.interaction_calls == []
    assert snapshot.outcome == ScrapeOutcome.MANUAL_ACTION_REQUIRED
    assert snapshot.url == original_url
    assert snapshot.final_url == redirect_url
    assert snapshot.extraction_method == "playwright"
    assert snapshot.raw_metadata["fetched_via"] == "playwright"
    assert "reason" in snapshot.raw_metadata


@pytest.mark.unit
@pytest.mark.parametrize(
    ("label", "challenge_html"),
    [
        (
            "recaptcha",
            "<html><head><title>Security Check</title>"
            '<script src="https://www.google.com/recaptcha/api.js"></script></head>'
            '<body><div class="g-recaptcha" data-sitekey="test-key"></div></body></html>',
        ),
        (
            "hcaptcha",
            "<html><head><title>Verification</title>"
            '<script src="https://js.hcaptcha.com/1/api.js"></script></head>'
            '<body><div class="h-captcha" data-sitekey="test-key"></div></body></html>',
        ),
        (
            "cloudflare_turnstile",
            "<html><head><title>Just a moment...</title>"
            '<script src="https://challenges.cloudflare.com/turnstile/v0/api.js"></script></head>'
            '<body><div class="cf-turnstile" data-sitekey="0x4AAA"></div></body></html>',
        ),
        (
            "antibot_text",
            "<html><head><title>Attention Required! | Cloudflare</title></head>"
            "<body><p>Please verify you are a human to continue.</p></body></html>",
        ),
        (
            "login_wall_fixture",
            (FIXTURES_DIR / "login_wall.html").read_text(encoding="utf-8"),
        ),
    ],
)
def test_fetch_aborts_immediately_on_captcha_antibot_or_login_wall(
    tmp_path: Path,
    label: str,
    challenge_html: str,
) -> None:
    """Presença de reCAPTCHA, hCaptcha, Turnstile, anti-bot ou login wall aborta com segurança."""
    url = f"https://empresa.gupy.io/jobs/{label}"
    page = FakePage(html=challenge_html)
    pw, _chromium, context = _build_factory(page)

    snapshot = fetch_job_with_playwright(
        url=url,
        user_data_dir=tmp_path / "profile",
        playwright_factory=lambda: pw,
    )

    assert context is not None and context.closed is True
    assert page.interaction_calls == []
    assert snapshot.outcome == ScrapeOutcome.MANUAL_ACTION_REQUIRED
    assert snapshot.url == url
    assert snapshot.final_url == url
    assert snapshot.extraction_method == "playwright"
    assert snapshot.raw_metadata["fetched_via"] == "playwright"
    assert "reason" in snapshot.raw_metadata


@pytest.mark.unit
def test_fetch_detects_closed_job_via_parser(tmp_path: Path) -> None:
    """HTML renderizado de vaga encerrada delega ao parser e retorna ScrapeOutcome.CLOSED."""
    closed_html = (FIXTURES_DIR / "closed_job.html").read_text(encoding="utf-8")
    url = "https://boards.greenhouse.io/acmecloud/jobs/expired-42"
    page = FakePage(html=closed_html)
    pw, _chromium, context = _build_factory(page)

    snapshot = fetch_job_with_playwright(
        url=url,
        user_data_dir=tmp_path / "profile",
        playwright_factory=lambda: pw,
    )

    assert context is not None and context.closed is True
    assert snapshot.outcome == ScrapeOutcome.CLOSED
    assert snapshot.url == url
    assert snapshot.final_url == url
    assert snapshot.plataforma == "Greenhouse"
    assert snapshot.raw_metadata["fetched_via"] == "playwright"


@pytest.mark.unit
def test_fetch_closes_context_and_returns_error_on_navigation_exception(
    tmp_path: Path,
) -> None:
    """Erro em page.goto() fecha o contexto em finally e retorna ScrapeOutcome.ERROR."""
    url = "https://empresa.gupy.io/jobs/timeout-99"
    page = FakePage(goto_error=TimeoutError("Page.goto: Timeout 20000ms exceeded"))
    pw, _chromium, context = _build_factory(page)

    snapshot = fetch_job_with_playwright(
        url=url,
        user_data_dir=tmp_path / "profile",
        playwright_factory=lambda: pw,
    )

    assert context is not None and context.closed is True
    assert pw.exited is True
    assert snapshot.outcome == ScrapeOutcome.ERROR
    assert snapshot.url == url
    assert snapshot.final_url == url
    assert snapshot.extraction_method == "none"
    assert snapshot.raw_metadata["fetched_via"] == "playwright"
    assert "Timeout 20000ms exceeded" in snapshot.raw_metadata["error"]


@pytest.mark.unit
def test_fetch_returns_error_when_playwright_launch_fails(tmp_path: Path) -> None:
    """Falha ao iniciar o Chromium retorna ScrapeOutcome.ERROR sem propagar exceção."""
    url = "https://acme.wd1.myworkdayjobs.com/en-US/External/job/123"
    pw, _chromium, _context = _build_factory(
        page=None,
        launch_error=RuntimeError("Browser executable not installed"),
    )

    snapshot = fetch_job_with_playwright(
        url=url,
        user_data_dir=tmp_path / "profile",
        playwright_factory=lambda: pw,
    )

    assert pw.exited is True
    assert snapshot.outcome == ScrapeOutcome.ERROR
    assert snapshot.url == url
    assert snapshot.final_url == url
    assert snapshot.extraction_method == "none"
    assert snapshot.raw_metadata["fetched_via"] == "playwright"
    assert "Browser executable not installed" in snapshot.raw_metadata["error"]
