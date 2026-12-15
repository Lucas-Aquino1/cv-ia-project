"""Núcleo determinístico do CV Copilot: domínio, configuração, SQLite e sync Excel."""

from __future__ import annotations

from cv_copilot.core.config import AiConfig, AppConfig, PathsConfig, PdfConfig, load_config
from cv_copilot.core.database import JobRepository
from cv_copilot.core.models import INACTIVE_STATUSES, JobRecord, JobStatus, normalize_url

__all__ = [
    "AiConfig",
    "AppConfig",
    "INACTIVE_STATUSES",
    "JobRecord",
    "JobRepository",
    "JobStatus",
    "PathsConfig",
    "PdfConfig",
    "load_config",
    "normalize_url",
]
