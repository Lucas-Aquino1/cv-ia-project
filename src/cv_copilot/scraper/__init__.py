"""Módulo determinístico (0 tokens) para extração de vagas de emprego."""

from __future__ import annotations

from cv_copilot.scraper.models import JobSnapshot, ScrapeOutcome
from cv_copilot.scraper.parsers import detect_language, detect_platform, parse_job_html

__all__ = [
    "JobSnapshot",
    "ScrapeOutcome",
    "detect_language",
    "detect_platform",
    "parse_job_html",
]
