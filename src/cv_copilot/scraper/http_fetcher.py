"""Cliente HTTP leve e determinístico (httpx) para coleta de páginas de vagas."""

from __future__ import annotations

from urllib.parse import urlparse

import httpx

from cv_copilot.scraper.models import JobSnapshot, ScrapeOutcome
from cv_copilot.scraper.parsers import detect_platform, parse_job_html

_DEFAULT_HEADERS: dict[str, str] = {
    "User-Agent": "cv-copilot/0.1 (+https://github.com/Lucas-Aquino1/cv-ia-project)",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
}

_GENERIC_LISTING_SEGMENTS: frozenset[str] = frozenset(
    {
        "careers",
        "career",
        "carreiras",
        "jobs",
        "job",
        "vagas",
        "vaga",
        "oportunidades",
        "openings",
        "positions",
    }
)


def _path_segments(url: str) -> list[str]:
    parsed = urlparse(url)
    return [segment.lower() for segment in parsed.path.split("/") if segment]


def _is_generic_careers_redirect(original_url: str, final_url: str) -> bool:
    """Detecta redirect de uma URL específica de vaga para uma home/listagem genérica."""
    orig_segments = _path_segments(original_url)
    final_segments = _path_segments(final_url)

    if orig_segments == final_segments:
        return False

    if len(orig_segments) <= len(final_segments):
        return False

    if not final_segments:
        return len(orig_segments) >= 2

    return len(final_segments) <= 2 and final_segments[-1] in _GENERIC_LISTING_SEGMENTS


def fetch_job_url(
    url: str,
    client: httpx.Client | None = None,
    timeout: float = 15.0,
) -> JobSnapshot:
    """Busca uma URL de vaga via HTTP GET com redirects e classifica o resultado."""
    plataforma = detect_platform(url)

    try:
        if client is not None:
            response = client.get(url, follow_redirects=True, timeout=timeout)
        else:
            with httpx.Client(
                follow_redirects=True,
                timeout=timeout,
                headers=_DEFAULT_HEADERS,
            ) as managed_client:
                response = managed_client.get(url)
    except httpx.HTTPError as exc:
        return JobSnapshot(
            url=url,
            final_url=url,
            outcome=ScrapeOutcome.ERROR,
            plataforma=plataforma,
            extraction_method="none",
            raw_metadata={
                "reason": "http_request_error",
                "error_type": type(exc).__name__,
                "error": str(exc),
            },
        )

    final_url = str(response.url)
    final_platform = detect_platform(final_url)
    status_code = response.status_code

    if status_code in (404, 410):
        return JobSnapshot(
            url=url,
            final_url=final_url,
            outcome=ScrapeOutcome.CLOSED,
            plataforma=final_platform,
            extraction_method="none",
            raw_metadata={
                "status_code": status_code,
                "reason": "http_not_found_or_gone",
            },
        )

    if status_code in (401, 403, 429):
        return JobSnapshot(
            url=url,
            final_url=final_url,
            outcome=ScrapeOutcome.MANUAL_ACTION_REQUIRED,
            plataforma=final_platform,
            extraction_method="none",
            raw_metadata={
                "status_code": status_code,
                "reason": "http_access_denied_or_rate_limited",
            },
        )

    if status_code >= 400:
        return JobSnapshot(
            url=url,
            final_url=final_url,
            outcome=ScrapeOutcome.ERROR,
            plataforma=final_platform,
            extraction_method="none",
            raw_metadata={
                "status_code": status_code,
                "reason": "http_error_status",
            },
        )

    if _is_generic_careers_redirect(url, final_url):
        return JobSnapshot(
            url=url,
            final_url=final_url,
            outcome=ScrapeOutcome.CLOSED,
            plataforma=final_platform,
            extraction_method="none",
            raw_metadata={
                "status_code": status_code,
                "reason": "redirected_to_careers_home",
            },
        )

    snapshot = parse_job_html(response.text, url=url, final_url=final_url)
    snapshot.raw_metadata["status_code"] = status_code
    return snapshot
