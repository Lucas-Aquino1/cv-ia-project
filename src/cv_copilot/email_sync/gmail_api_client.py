"""Adaptador para Gmail API v1 com suporte a checkpoint via historyId e injeção offline."""

from __future__ import annotations

import base64
import contextlib
from pathlib import Path
from typing import Any

from cv_copilot.core.models import utc_now_iso
from cv_copilot.email_sync.imap_client import _html_to_text, _make_snippet
from cv_copilot.email_sync.models import EmailMessage, SyncCheckpoint

GMAIL_READONLY_SCOPES: tuple[str, ...] = ("https://www.googleapis.com/auth/gmail.readonly",)


def _decode_base64url(data: str) -> str:
    """Decodifica payload base64url do Gmail API tolerando ausência de padding `=`."""
    if not data:
        return ""
    padded = data + ("=" * (-len(data) % 4))
    raw_bytes = base64.urlsafe_b64decode(padded.encode("ascii"))
    return raw_bytes.decode("utf-8", errors="replace")


def _extract_gmail_body(payload: dict[str, Any]) -> str:
    """Percorre recursivamente o payload do Gmail API priorizando text/plain sobre text/html."""
    plain_parts: list[str] = []
    html_parts: list[str] = []

    def _walk(node: dict[str, Any]) -> None:
        mime_type = str(node.get("mimeType", "")).lower()
        body_info = node.get("body") or {}
        raw_data = body_info.get("data")

        if raw_data and mime_type == "text/plain":
            decoded = _decode_base64url(str(raw_data)).strip()
            if decoded:
                plain_parts.append(decoded)
        elif raw_data and mime_type == "text/html":
            decoded = _decode_base64url(str(raw_data)).strip()
            if decoded:
                html_parts.append(decoded)

        for child in node.get("parts") or []:
            if isinstance(child, dict):
                _walk(child)

    _walk(payload)

    if plain_parts:
        return "\n\n".join(plain_parts)
    if html_parts:
        return _html_to_text("\n".join(html_parts))
    return ""


def _max_history_id(current: str | None, candidate: Any) -> str | None:
    """Retorna o maior historyId numérico entre o valor atual e um candidato."""
    if candidate is None:
        return current
    cand_str = str(candidate).strip()
    if not cand_str:
        return current
    if current is None:
        return cand_str
    if current.isdigit() and cand_str.isdigit():
        return cand_str if int(cand_str) >= int(current) else current
    return cand_str


def _parse_gmail_message(raw_msg: dict[str, Any]) -> EmailMessage:
    """Converte resposta `messages().get(format='full')` em `EmailMessage`."""
    payload = raw_msg.get("payload") or {}
    headers_list = payload.get("headers") or []

    raw_headers: dict[str, str] = {}
    headers_lower: dict[str, str] = {}
    for entry in headers_list:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name", "")).strip()
        value = str(entry.get("value", "")).strip()
        if name:
            raw_headers[name] = value
            headers_lower[name.lower()] = value

    gmail_id = str(raw_msg.get("id", "")).strip()
    message_id = headers_lower.get("message-id") or gmail_id
    sender = headers_lower.get("from", "")
    subject = headers_lower.get("subject", "")
    date = headers_lower.get("date", "")
    body = _extract_gmail_body(payload)
    snippet = str(raw_msg.get("snippet", "")).strip() or _make_snippet(body)

    return EmailMessage(
        message_id=message_id,
        uid=None,
        sender=sender,
        subject=subject,
        date=date,
        snippet=snippet,
        body=body,
        raw_headers=raw_headers,
    )


class GmailApiClient:
    """Adaptador Gmail API v1 com injeção de `service` para testes 100% offline."""

    def __init__(
        self,
        service: Any | None = None,
        user_id: str = "me",
        query: str = "newer_than:14d",
        token_path: Path | None = None,
        credentials_path: Path | None = None,
    ) -> None:
        self._service = service
        self._user_id = user_id
        self._query = query
        self._token_path = token_path
        self._credentials_path = credentials_path

    def _get_service(self) -> Any:
        if self._service is not None:
            return self._service

        try:
            from google.oauth2.credentials import Credentials  # type: ignore[import-not-found]
            from googleapiclient.discovery import build  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "Dependências opcionais da Gmail API não instaladas "
                "(google-api-python-client e google-auth). Instale-as ou injete `service`."
            ) from exc

        if self._token_path is None or not self._token_path.exists():
            raise RuntimeError(
                "Token OAuth da Gmail API ausente: forneça `token_path` válido ou um "
                "`service` já autenticado."
            )

        creds = Credentials.from_authorized_user_file(
            str(self._token_path),
            list(GMAIL_READONLY_SCOPES),
        )
        self._service = build("gmail", "v1", credentials=creds)
        return self._service

    def _collect_ids_from_history(
        self,
        service: Any,
        start_history_id: str,
        limit: int,
    ) -> tuple[list[str], str | None]:
        response = (
            service.users()
            .history()
            .list(
                userId=self._user_id,
                startHistoryId=start_history_id,
                historyTypes=["messageAdded"],
                maxResults=limit,
            )
            .execute()
        )
        latest_history_id = _max_history_id(start_history_id, response.get("historyId"))

        seen: set[str] = set()
        message_ids: list[str] = []
        for entry in response.get("history") or []:
            for added in entry.get("messagesAdded") or []:
                msg_meta = added.get("message") or {}
                msg_id = str(msg_meta.get("id", "")).strip()
                if msg_id and msg_id not in seen:
                    seen.add(msg_id)
                    message_ids.append(msg_id)
                    if limit > 0 and len(message_ids) >= limit:
                        return message_ids, latest_history_id

        return message_ids, latest_history_id

    def _collect_ids_from_list(
        self,
        service: Any,
        limit: int,
    ) -> tuple[list[str], str | None]:
        response = (
            service.users()
            .messages()
            .list(
                userId=self._user_id,
                q=self._query,
                maxResults=limit,
            )
            .execute()
        )
        seen: set[str] = set()
        message_ids: list[str] = []
        for item in response.get("messages") or []:
            msg_id = str(item.get("id", "")).strip()
            if msg_id and msg_id not in seen:
                seen.add(msg_id)
                message_ids.append(msg_id)
                if limit > 0 and len(message_ids) >= limit:
                    break

        profile_history_id: str | None = None
        if not message_ids:
            with contextlib.suppress(Exception):
                profile = service.users().getProfile(userId=self._user_id).execute()
                profile_history_id = _max_history_id(None, profile.get("historyId"))

        return message_ids, profile_history_id

    def fetch_new_messages(
        self,
        checkpoint: SyncCheckpoint,
        limit: int = 50,
    ) -> tuple[list[EmailMessage], SyncCheckpoint]:
        """Busca mensagens novas usando `history().list()` ou `messages().list()` na 1ª sync."""
        service = self._get_service()
        latest_history_id = checkpoint.last_history_id

        if checkpoint.last_history_id:
            message_ids, history_id = self._collect_ids_from_history(
                service,
                checkpoint.last_history_id,
                limit,
            )
            latest_history_id = _max_history_id(latest_history_id, history_id)
        else:
            message_ids, profile_history_id = self._collect_ids_from_list(service, limit)
            latest_history_id = _max_history_id(latest_history_id, profile_history_id)

        messages: list[EmailMessage] = []
        for msg_id in message_ids:
            raw_msg = (
                service.users()
                .messages()
                .get(userId=self._user_id, id=msg_id, format="full")
                .execute()
            )
            latest_history_id = _max_history_id(latest_history_id, raw_msg.get("historyId"))
            messages.append(_parse_gmail_message(raw_msg))

        updated_checkpoint = SyncCheckpoint(
            last_uid=checkpoint.last_uid,
            last_history_id=latest_history_id,
            updated_at=utc_now_iso(),
        )
        return messages, updated_checkpoint
