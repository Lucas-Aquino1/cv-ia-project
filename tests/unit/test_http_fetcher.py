"""Testes unitários offline do cliente HTTP de vagas usando httpx.MockTransport."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from cv_copilot.scraper import ScrapeOutcome, fetch_job_url

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "jobs"


@pytest.mark.unit
def test_fetch_job_url_200_returns_parsed_snapshot() -> None:
    """HTTP 200 com JSON-LD válido retorna ScrapeOutcome.OK e metadados completos."""
    fixture_html = (FIXTURES_DIR / "greenhouse_jsonld.html").read_text(encoding="utf-8")
    url = "https://boards.greenhouse.io/acmecloud/jobs/4123456"

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == url
        return httpx.Response(200, text=fixture_html, headers={"content-type": "text/html"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        snapshot = fetch_job_url(url, client=client)
        assert not client.is_closed

    assert snapshot.outcome == ScrapeOutcome.OK
    assert snapshot.url == url
    assert snapshot.final_url == url
    assert snapshot.empresa == "Acme Cloud"
    assert snapshot.cargo == "Senior Backend Engineer (Python)"
    assert snapshot.plataforma == "Greenhouse"
    assert snapshot.extraction_method == "json_ld"
    assert snapshot.raw_metadata["status_code"] == 200


@pytest.mark.unit
@pytest.mark.parametrize("status_code", [404, 410])
def test_fetch_job_url_404_and_410_return_closed(status_code: int) -> None:
    """HTTP 404 e 410 classificam imediatamente a vaga como ScrapeOutcome.CLOSED."""
    url = "https://boards.greenhouse.io/acmecloud/jobs/999999"

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, text="Not Found")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        snapshot = fetch_job_url(url, client=client)

    assert snapshot.outcome == ScrapeOutcome.CLOSED
    assert snapshot.plataforma == "Greenhouse"
    assert snapshot.extraction_method == "none"
    assert snapshot.raw_metadata["status_code"] == status_code


@pytest.mark.unit
@pytest.mark.parametrize("status_code", [403, 429])
def test_fetch_job_url_403_and_429_return_manual_action_required(status_code: int) -> None:
    """HTTP 403 e 429 nunca tentam burlar bloqueio e retornam MANUAL_ACTION_REQUIRED."""
    url = "https://www.linkedin.com/jobs/view/1234567890/"

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, text="Access Denied")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        snapshot = fetch_job_url(url, client=client)

    assert snapshot.outcome == ScrapeOutcome.MANUAL_ACTION_REQUIRED
    assert snapshot.plataforma == "LinkedIn"
    assert snapshot.extraction_method == "none"
    assert snapshot.raw_metadata["status_code"] == status_code


@pytest.mark.unit
@pytest.mark.parametrize(
    ("original_url", "redirect_target"),
    [
        (
            "https://acme.example.com/careers/jobs/4123456",
            "https://acme.example.com/careers",
        ),
        (
            "https://empresa.gupy.io/jobs/987654",
            "https://empresa.gupy.io/jobs/",
        ),
        (
            "https://careers.technova.example.com/vagas/python-senior-123",
            "https://careers.technova.example.com/vagas",
        ),
    ],
)
def test_fetch_job_url_generic_careers_redirect_returns_closed(
    original_url: str,
    redirect_target: str,
) -> None:
    """Redirect de URL específica de vaga para listagem genérica retorna CLOSED."""

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == original_url:
            return httpx.Response(302, headers={"Location": redirect_target})
        return httpx.Response(
            200,
            text="<html><body><main><h1>Carreiras</h1><p>Veja todas as vagas abertas na empresa "
            "para engenharia, produto, design e operações.</p></main></body></html>",
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        snapshot = fetch_job_url(original_url, client=client)

    assert snapshot.outcome == ScrapeOutcome.CLOSED
    assert snapshot.url == original_url
    assert snapshot.final_url == redirect_target
    assert snapshot.extraction_method == "none"
    assert snapshot.raw_metadata["reason"] == "redirected_to_careers_home"


@pytest.mark.unit
def test_fetch_job_url_canonical_slug_redirect_still_parses_job() -> None:
    """Redirect para URL canônica da mesma vaga continua extraindo normalmente."""
    fixture_html = (FIXTURES_DIR / "greenhouse_jsonld.html").read_text(encoding="utf-8")
    original_url = "https://boards.greenhouse.io/acmecloud/jobs/4123456"
    canonical_url = "https://boards.greenhouse.io/acmecloud/jobs/4123456-senior-backend"

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == original_url:
            return httpx.Response(301, headers={"Location": canonical_url})
        return httpx.Response(200, text=fixture_html)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        snapshot = fetch_job_url(original_url, client=client)

    assert snapshot.outcome == ScrapeOutcome.OK
    assert snapshot.url == original_url
    assert snapshot.final_url == canonical_url
    assert snapshot.cargo == "Senior Backend Engineer (Python)"


@pytest.mark.unit
@pytest.mark.parametrize(
    "exc_factory",
    [
        lambda req: httpx.ReadTimeout("timed out", request=req),
        lambda req: httpx.ConnectError("connection refused", request=req),
    ],
)
def test_fetch_job_url_network_and_timeout_errors_return_error(
    exc_factory: object,
) -> None:
    """Exceções httpx.HTTPError (timeout/rede) retornam ScrapeOutcome.ERROR sem propagar."""
    url = "https://jobs.lever.co/acme/backend-engineer"

    def handler(request: httpx.Request) -> httpx.Response:
        assert callable(exc_factory)
        raise exc_factory(request)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        snapshot = fetch_job_url(url, client=client, timeout=2.0)

    assert snapshot.outcome == ScrapeOutcome.ERROR
    assert snapshot.url == url
    assert snapshot.final_url == url
    assert snapshot.plataforma == "Lever"
    assert snapshot.extraction_method == "none"
    assert "error_type" in snapshot.raw_metadata


@pytest.mark.unit
def test_fetch_job_url_5xx_returns_error() -> None:
    """Erros HTTP 5xx retornam ScrapeOutcome.ERROR com status_code registrado."""
    url = "https://jobs.ashbyhq.com/acme/1234"

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="Service Unavailable")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        snapshot = fetch_job_url(url, client=client)

    assert snapshot.outcome == ScrapeOutcome.ERROR
    assert snapshot.raw_metadata["status_code"] == 503


@pytest.mark.unit
def test_fetch_job_url_200_with_login_wall_html_returns_manual_action_required() -> None:
    """HTTP 200 contendo login wall delega ao parser e retorna MANUAL_ACTION_REQUIRED."""
    login_html = (FIXTURES_DIR / "login_wall.html").read_text(encoding="utf-8")
    url = "https://www.linkedin.com/jobs/view/555555/"

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=login_html)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        snapshot = fetch_job_url(url, client=client)

    assert snapshot.outcome == ScrapeOutcome.MANUAL_ACTION_REQUIRED
    assert snapshot.raw_metadata["status_code"] == 200
