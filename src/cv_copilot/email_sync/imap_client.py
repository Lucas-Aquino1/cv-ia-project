"""Cliente IMAP (Gmail + Senha de App) para leitura incremental de e-mails."""

from __future__ import annotations

import contextlib
import email
import email.policy
import imaplib
import os
import re
from collections.abc import Callable
from email.header import decode_header, make_header
from email.message import Message
from html.parser import HTMLParser
from typing import Any

from cv_copilot.core.models import utc_now_iso
from cv_copilot.email_sync.models import EmailMessage, SyncCheckpoint


class _PlainTextHTMLParser(HTMLParser):
    """Extrai texto legível de HTML ignorando blocos de estilo e script."""

    _SKIP_TAGS = frozenset({"script", "style", "head"})
    _BREAK_TAGS = frozenset({"br", "p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lowered = tag.lower()
        if lowered in self._SKIP_TAGS:
            self._skip_depth += 1
        elif self._skip_depth == 0 and lowered in self._BREAK_TAGS:
            self._chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        lowered = tag.lower()
        if lowered in self._SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        elif self._skip_depth == 0 and lowered in self._BREAK_TAGS:
            self._chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0 and data:
            self._chunks.append(data)

    def get_text(self) -> str:
        raw = "".join(self._chunks)
        lines = [re.sub(r"[ \t]+", " ", line).strip() for line in raw.splitlines()]
        return "\n".join(line for line in lines if line)


def _html_to_text(html_content: str) -> str:
    """Converte corpo HTML em texto plano limpo sem dependências externas."""
    parser = _PlainTextHTMLParser()
    parser.feed(html_content)
    parser.close()
    return parser.get_text()


def _make_snippet(body: str, max_len: int = 200) -> str:
    """Gera resumo compacto de uma linha a partir do corpo do e-mail."""
    collapsed = re.sub(r"\s+", " ", body).strip()
    return collapsed[:max_len]


def _decode_mime_header(value: Any) -> str:
    """Decodifica cabeçalhos MIME (incluindo RFC 2047 UTF-8/ISO-8859-1)."""
    if value is None:
        return ""
    text = str(value).strip()
    if not text:
        return ""
    try:
        return str(make_header(decode_header(text))).strip()
    except Exception:
        return text


def _decode_part_payload(part: Message) -> str:
    """Decodifica o payload textual de uma parte MIME com fallback UTF-8 seguro."""
    payload = part.get_payload(decode=True)
    if payload is None:
        raw_str = part.get_payload()
        return raw_str if isinstance(raw_str, str) else ""

    charset = part.get_content_charset() or "utf-8"
    try:
        return payload.decode(charset, errors="replace")
    except LookupError:
        return payload.decode("utf-8", errors="replace")


def _extract_mime_body(parsed: Message) -> str:
    """Extrai corpo preferindo text/plain e usando text/html como fallback."""
    if parsed.is_multipart():
        plain_parts: list[str] = []
        html_parts: list[str] = []

        for part in parsed.walk():
            if part.is_multipart():
                continue
            disposition = (part.get_content_disposition() or "").lower()
            if disposition == "attachment":
                continue

            content_type = part.get_content_type().lower()
            if content_type == "text/plain":
                text = _decode_part_payload(part).strip()
                if text:
                    plain_parts.append(text)
            elif content_type == "text/html":
                html_text = _decode_part_payload(part).strip()
                if html_text:
                    html_parts.append(html_text)

        if plain_parts:
            return "\n\n".join(plain_parts)
        if html_parts:
            return _html_to_text("\n".join(html_parts))
        return ""

    content_type = parsed.get_content_type().lower()
    content = _decode_part_payload(parsed).strip()
    if content_type == "text/html":
        return _html_to_text(content)
    return content


def _extract_raw_bytes(fetch_data: list[Any]) -> bytes | None:
    """Localiza o payload bruto RFC 822 retornado por IMAP `uid('fetch', ...)`."""
    for item in fetch_data:
        if isinstance(item, tuple) and len(item) >= 2 and isinstance(item[1], bytes | bytearray):
            return bytes(item[1])
    return None


def _parse_uid_list(search_data: list[Any]) -> list[str]:
    """Extrai lista ordenada e sem duplicatas de UIDs numéricos retornados pela busca IMAP."""
    uids: set[int] = set()
    for item in search_data:
        if not item:
            continue
        decoded = (
            item.decode("ascii", errors="ignore")
            if isinstance(item, bytes | bytearray)
            else str(item)
        )
        for token in decoded.split():
            if token.isdigit():
                uids.add(int(token))
    return [str(uid) for uid in sorted(uids)]


class ImapGmailClient:
    """Adaptador IMAP4_SSL para leitura incremental de mensagens usando UID checkpoint."""

    def __init__(
        self,
        username: str | None = None,
        app_password: str | None = None,
        host: str = "imap.gmail.com",
        port: int = 993,
        mailbox: str = "INBOX",
        imap_factory: Callable[..., Any] | None = None,
    ) -> None:
        self._username = username
        self._app_password = app_password
        self._host = host
        self._port = port
        self._mailbox = mailbox
        self._imap_factory = imap_factory

    def _resolve_credentials(self) -> tuple[str, str]:
        username = (
            self._username if self._username is not None else os.getenv("GMAIL_IMAP_USER", "")
        ).strip()
        app_password = (
            self._app_password
            if self._app_password is not None
            else os.getenv("GMAIL_APP_PASSWORD", "")
        ).strip()
        if not username or not app_password:
            raise ValueError(
                "Credenciais IMAP ausentes: informe username/app_password ou defina "
                "GMAIL_IMAP_USER e GMAIL_APP_PASSWORD no ambiente."
            )
        return username, app_password

    def fetch_new_messages(
        self,
        checkpoint: SyncCheckpoint,
        limit: int = 50,
    ) -> tuple[list[EmailMessage], SyncCheckpoint]:
        """Busca mensagens com UID estritamente maior que `checkpoint.last_uid`."""
        username, app_password = self._resolve_credentials()
        factory = self._imap_factory or imaplib.IMAP4_SSL
        conn = factory(self._host, self._port)
        mailbox_selected = False

        try:
            login_status, _ = conn.login(username, app_password)
            if str(login_status).upper() != "OK":
                raise RuntimeError(f"Falha no login IMAP: status {login_status!r}")

            select_status, _ = conn.select(self._mailbox, readonly=True)
            if str(select_status).upper() != "OK":
                raise RuntimeError(
                    f"Falha ao selecionar caixa {self._mailbox!r}: status {select_status!r}"
                )
            mailbox_selected = True

            last_uid_int = (
                int(checkpoint.last_uid)
                if checkpoint.last_uid is not None and checkpoint.last_uid.isdigit()
                else None
            )
            criteria = f"UID {last_uid_int + 1}:*" if last_uid_int is not None else "ALL"
            search_status, search_data = conn.uid("search", None, criteria)
            if str(search_status).upper() != "OK":
                raise RuntimeError(f"Falha na busca IMAP ({criteria}): status {search_status!r}")

            uids = _parse_uid_list(search_data or [])
            if last_uid_int is not None:
                uids = [uid for uid in uids if int(uid) > last_uid_int]

            if limit > 0 and len(uids) > limit:
                uids = uids[-limit:] if last_uid_int is None else uids[:limit]

            messages: list[EmailMessage] = []
            highest_uid = checkpoint.last_uid

            for uid in uids:
                fetch_status, fetch_data = conn.uid("fetch", uid, "(RFC822)")
                if str(fetch_status).upper() != "OK":
                    continue
                raw_bytes = _extract_raw_bytes(fetch_data or [])
                if raw_bytes is None:
                    continue

                parsed = email.message_from_bytes(raw_bytes, policy=email.policy.default)
                raw_headers = {
                    key: _decode_mime_header(val) for key, val in parsed.items() if key is not None
                }
                sender = _decode_mime_header(parsed.get("From"))
                subject = _decode_mime_header(parsed.get("Subject"))
                date = _decode_mime_header(parsed.get("Date"))
                message_id = _decode_mime_header(parsed.get("Message-ID")) or f"imap-uid-{uid}"
                body = _extract_mime_body(parsed)
                snippet = _make_snippet(body)

                messages.append(
                    EmailMessage(
                        message_id=message_id,
                        uid=uid,
                        sender=sender,
                        subject=subject,
                        date=date,
                        snippet=snippet,
                        body=body,
                        raw_headers=raw_headers,
                    )
                )
                highest_uid = uid

            updated_checkpoint = SyncCheckpoint(
                last_uid=highest_uid,
                last_history_id=checkpoint.last_history_id,
                updated_at=utc_now_iso(),
            )
            return messages, updated_checkpoint
        finally:
            if mailbox_selected:
                with contextlib.suppress(Exception):
                    conn.close()
            with contextlib.suppress(Exception):
                conn.logout()
