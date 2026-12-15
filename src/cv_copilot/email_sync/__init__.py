"""Módulo de sincronização de e-mails e classificação determinística de status de vagas."""

from __future__ import annotations

from cv_copilot.email_sync.gmail_api_client import GmailApiClient
from cv_copilot.email_sync.imap_client import ImapGmailClient
from cv_copilot.email_sync.models import (
    EmailClassification,
    EmailClient,
    EmailMatchResult,
    EmailMessage,
    SyncCheckpoint,
    load_checkpoint,
    save_checkpoint,
)
from cv_copilot.email_sync.rules import (
    KNOWN_ATS_DOMAINS,
    classify_email_deterministic,
    extract_sender_domain,
    is_ats_sender,
)

__all__ = [
    "EmailClassification",
    "EmailClient",
    "EmailMatchResult",
    "EmailMessage",
    "GmailApiClient",
    "ImapGmailClient",
    "KNOWN_ATS_DOMAINS",
    "SyncCheckpoint",
    "classify_email_deterministic",
    "extract_sender_domain",
    "is_ats_sender",
    "load_checkpoint",
    "save_checkpoint",
]
