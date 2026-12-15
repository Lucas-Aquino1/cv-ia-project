"""Módulo determinístico (0 tokens) para extração de vagas de emprego."""

from __future__ import annotations

from cv_copilot.scraper.http_fetcher import fetch_job_url
from cv_copilot.scraper.models import JobSnapshot, ScrapeOutcome
from cv_copilot.scraper.parsers import detect_language, detect_platform, parse_job_html
from cv_copilot.scraper.playwright_fetcher import fetch_job_with_playwright

__all__ = [
    "JobSnapshot",
    "ScrapeOutcome",
    "detect_language",
    "detect_platform",
    "fetch_job_url",
    "fetch_job_with_playwright",
    "parse_job_html",
]
