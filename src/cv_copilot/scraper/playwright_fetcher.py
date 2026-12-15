"""Fallback Playwright com perfil persistente e aborto seguro em login/CAPTCHA."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

from cv_copilot.scraper.models import JobSnapshot, ScrapeOutcome
from cv_copilot.scraper.parsers import detect_platform, parse_job_html

_LOGIN_REDIRECT_HOSTS: frozenset[str] = frozenset(
    {
        "accounts.google.com",
        "login.microsoftonline.com",
        "login.live.com",
    }
)

_LOGIN_PATH_SEGMENT_RE = re.compile(
    r"^(login|signin|sign-in|log-in|auth|checkpoint)(\.[a-z0-9]+)?$"
)

_ANTIBOT_HTML_MARKERS: tuple[tuple[str, str], ...] = (
    ("g-recaptcha", "captcha_recaptcha"),
    ("google.com/recaptcha", "captcha_recaptcha"),
    ("recaptcha/api.js", "captcha_recaptcha"),
    ("h-captcha", "captcha_hcaptcha"),
    ("hcaptcha.com", "captcha_hcaptcha"),
    ("cf-turnstile", "captcha_cloudflare_turnstile"),
    ("challenges.cloudflare.com/turnstile", "captcha_cloudflare_turnstile"),
    ("turnstile/v0", "captcha_cloudflare_turnstile"),
    ("/cdn-cgi/challenge-platform", "antibot_cloudflare_challenge"),
    ("cf-browser-verification", "antibot_cloudflare_challenge"),
    ("cf-challenge", "antibot_cloudflare_challenge"),
    ("px-captcha", "antibot_perimeterx"),
    ("captcha-delivery.com", "antibot_datadome"),
    ("arkoselabs.com", "antibot_arkose"),
    ("funcaptcha", "antibot_funcaptcha"),
)

_ANTIBOT_TEXT_PHRASES: tuple[tuple[str, str], ...] = (
    ("verify you are human", "antibot_human_verification"),
    ("please verify you are a human", "antibot_human_verification"),
    ("verifique que voce e humano", "antibot_human_verification"),
    ("checking your browser", "antibot_browser_check"),
    ("attention required! | cloudflare", "antibot_cloudflare_challenge"),
    ("just a moment...", "antibot_cloudflare_challenge"),
    ("enable javascript and cookies to continue", "antibot_challenge_gate"),
    ("complete the security check", "antibot_security_check"),
    ("unusual traffic from your computer", "antibot_unusual_traffic"),
    ("i am not a robot", "captcha_challenge"),
    ("nao sou um robo", "captcha_challenge"),
)

_LOGIN_WALL_TEXT_PHRASES: tuple[tuple[str, str], ...] = (
    ("sign in to apply", "login_wall"),
    ("log in to apply", "login_wall"),
    ("sign in to view", "login_wall"),
    ("log in to view", "login_wall"),
    ("sign in to continue", "login_wall"),
    ("log in to continue", "login_wall"),
    ("sign in to your account", "login_wall"),
    ("log in to your account", "login_wall"),
    ("faca login para continuar", "login_wall"),
    ("faca login para se candidatar", "login_wall"),
    ("entre para se candidatar", "login_wall"),
    ("entre para continuar", "login_wall"),
    ("acesse sua conta para continuar", "login_wall"),
)

_IGNORED_TEXT_TAGS: frozenset[str] = frozenset({"script", "style", "noscript", "svg"})
_MULTI_SPACE_RE = re.compile(r"\s+")


def _default_playwright_factory() -> Any:
    """Carrega playwright.sync_api sob demanda para manter testes e CI offline."""
    from playwright.sync_api import sync_playwright

    return sync_playwright()


def _normalize_for_matching(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    ascii_text = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return _MULTI_SPACE_RE.sub(" ", ascii_text.lower()).strip()


def _detect_login_redirect(final_url: str) -> tuple[str, str] | None:
    """Detecta redirecionamento para telas de autenticação/login."""
    parsed = urlparse(final_url)
    hostname = (parsed.hostname or "").lower()

    for blocked_host in _LOGIN_REDIRECT_HOSTS:
        if hostname == blocked_host or hostname.endswith(f".{blocked_host}"):
            return "login_redirect", blocked_host

    for segment in parsed.path.split("/"):
        cleaned = segment.strip().lower()
        if cleaned and _LOGIN_PATH_SEGMENT_RE.fullmatch(cleaned):
            return "login_redirect", f"/{cleaned}"

    return None


def _collect_visible_text(node: Tag | BeautifulSoup, parts: list[str]) -> None:
    for child in node.children:
        if isinstance(child, Comment):
            continue
        if isinstance(child, NavigableString):
            stripped = str(child).strip()
            if stripped:
                parts.append(stripped)
            continue
        if isinstance(child, Tag) and child.name not in _IGNORED_TEXT_TAGS:
            _collect_visible_text(child, parts)


def _extract_signal_text(html: str) -> str:
    soup = BeautifulSoup(html or "", "html.parser")
    parts: list[str] = []

    if soup.title is not None:
        title_text = soup.title.get_text(" ", strip=True)
        if title_text:
            parts.append(title_text)

    root: Tag | BeautifulSoup = soup.body if soup.body is not None else soup
    _collect_visible_text(root, parts)
    return _normalize_for_matching(" ".join(parts))


def _detect_html_block_signal(html: str) -> tuple[str, str] | None:
    """Detecta CAPTCHA, Turnstile, desafio anti-bot ou login wall no HTML renderizado."""
    lowered_html = (html or "").lower()
    for marker, reason in _ANTIBOT_HTML_MARKERS:
        if marker in lowered_html:
            return reason, marker

    normalized_text = _extract_signal_text(html)
    for phrase, reason in _ANTIBOT_TEXT_PHRASES:
        if phrase in normalized_text:
            return reason, phrase

    for phrase, reason in _LOGIN_WALL_TEXT_PHRASES:
        if phrase in normalized_text:
            return reason, phrase

    return None


def _manual_action_snapshot(
    *,
    url: str,
    final_url: str,
    reason: str,
    detected_signal: str,
) -> JobSnapshot:
    return JobSnapshot(
        url=url,
        final_url=final_url,
        outcome=ScrapeOutcome.MANUAL_ACTION_REQUIRED,
        plataforma=detect_platform(final_url),
        extraction_method="playwright",
        raw_metadata={
            "fetched_via": "playwright",
            "reason": reason,
            "detected_signal": detected_signal,
        },
    )


def fetch_job_with_playwright(
    url: str,
    user_data_dir: Path,
    headless: bool = True,
    timeout_ms: int = 20_000,
    playwright_factory: Callable[[], Any] | None = None,
) -> JobSnapshot:
    """Renderiza uma página de vaga via Playwright com perfil persistente e aborto seguro.

    Nunca tenta clicar, resolver, aguardar ou burlar CAPTCHAs, desafios anti-bot
    ou telas de login; nessas situações aborta imediatamente retornando
    ``ScrapeOutcome.MANUAL_ACTION_REQUIRED``.
    """
    profile_dir = Path(user_data_dir)
    factory = playwright_factory or _default_playwright_factory

    try:
        profile_dir.mkdir(parents=True, exist_ok=True)
        with factory() as playwright:
            context = playwright.chromium.launch_persistent_context(
                user_data_dir=str(profile_dir),
                headless=headless,
            )
            try:
                existing_pages = getattr(context, "pages", None) or []
                page = existing_pages[0] if existing_pages else context.new_page()
                page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                final_url = str(getattr(page, "url", "") or url)

                login_redirect = _detect_login_redirect(final_url)
                if login_redirect is not None:
                    reason, signal = login_redirect
                    return _manual_action_snapshot(
                        url=url,
                        final_url=final_url,
                        reason=reason,
                        detected_signal=signal,
                    )

                html = page.content()
            finally:
                context.close()
    except Exception as exc:
        return JobSnapshot(
            url=url,
            final_url=url,
            outcome=ScrapeOutcome.ERROR,
            plataforma=detect_platform(url),
            extraction_method="none",
            raw_metadata={
                "fetched_via": "playwright",
                "error": str(exc),
                "error_type": type(exc).__name__,
            },
        )

    block_signal = _detect_html_block_signal(html)
    if block_signal is not None:
        reason, signal = block_signal
        return _manual_action_snapshot(
            url=url,
            final_url=final_url,
            reason=reason,
            detected_signal=signal,
        )

    snapshot = parse_job_html(html, url=final_url)
    snapshot.url = url
    snapshot.final_url = final_url
    snapshot.raw_metadata["fetched_via"] = "playwright"
    if snapshot.outcome == ScrapeOutcome.MANUAL_ACTION_REQUIRED:
        snapshot.extraction_method = "playwright"
    return snapshot
