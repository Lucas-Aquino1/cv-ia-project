"""Testes unitários offline para os adaptadores ImapGmailClient e GmailApiClient."""

from __future__ import annotations

import base64
from email.header import Header
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Any

import pytest

import cv_copilot.email_sync as email_sync
from cv_copilot.email_sync.gmail_api_client import GmailApiClient
from cv_copilot.email_sync.imap_client import ImapGmailClient
from cv_copilot.email_sync.models import EmailClient, SyncCheckpoint


def _build_raw_mime(
    *,
    sender: str,
    subject: str,
    message_id: str,
    date: str = "Tue, 15 Dec 2026 10:00:00 +0000",
    plain_body: str | None = None,
    html_body: str | None = None,
) -> bytes:
    """Constrói mensagem RFC 822 sintética com suporte a cabeçalhos UTF-8 e multipart."""
    if plain_body is not None and html_body is not None:
        msg: Any = MIMEMultipart("alternative")
        msg.attach(MIMEText(plain_body, "plain", "utf-8"))
        msg.attach(MIMEText(html_body, "html", "utf-8"))
    elif html_body is not None:
        msg = MIMEText(html_body, "html", "utf-8")
    else:
        msg = MIMEText(plain_body or "", "plain", "utf-8")

    msg["From"] = str(Header(sender, "utf-8")) if not sender.isascii() else sender
    msg["To"] = "candidate@example.com"
    msg["Subject"] = str(Header(subject, "utf-8")) if not subject.isascii() else subject
    msg["Date"] = date
    msg["Message-ID"] = message_id
    return msg.as_bytes()


class FakeImapConnection:
    """Conexão IMAP4_SSL falsa para testes determinísticos sem rede."""

    def __init__(
        self,
        messages_by_uid: dict[str, bytes],
        *,
        search_uids: list[str] | None = None,
        fail_on_fetch_uid: str | None = None,
    ) -> None:
        self.messages_by_uid = messages_by_uid
        self.search_uids = search_uids
        self.fail_on_fetch_uid = fail_on_fetch_uid
        self.logged_in: tuple[str, str] | None = None
        self.selected: tuple[str, bool] | None = None
        self.search_queries: list[str] = []
        self.fetched_uids: list[str] = []
        self.closed = False
        self.logged_out = False

    def login(self, user: str, password: str) -> tuple[str, list[bytes]]:
        self.logged_in = (user, password)
        return ("OK", [b"Logged in"])

    def select(self, mailbox: str = "INBOX", readonly: bool = False) -> tuple[str, list[bytes]]:
        self.selected = (mailbox, readonly)
        return ("OK", [str(len(self.messages_by_uid)).encode("ascii")])

    def uid(self, command: str, *args: Any) -> tuple[str, list[Any]]:
        cmd = command.lower()
        if cmd == "search":
            query = str(args[-1])
            self.search_queries.append(query)
            uids = (
                self.search_uids
                if self.search_uids is not None
                else sorted(self.messages_by_uid.keys(), key=int)
            )
            return ("OK", [" ".join(uids).encode("ascii")])

        if cmd == "fetch":
            uid = str(args[0])
            self.fetched_uids.append(uid)
            if self.fail_on_fetch_uid == uid:
                raise RuntimeError(f"Erro simulado ao buscar UID {uid}")
            raw_bytes = self.messages_by_uid[uid]
            return ("OK", [(f"1 (UID {uid} RFC822 {{{len(raw_bytes)}}})".encode(), raw_bytes)])

        raise AssertionError(f"Comando IMAP inesperado: {command}")

    def close(self) -> tuple[str, list[bytes]]:
        self.closed = True
        return ("OK", [b"Closed"])

    def logout(self) -> tuple[str, list[bytes]]:
        self.logged_out = True
        return ("BYE", [b"Logout"])


def _b64url_no_padding(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii").rstrip("=")


class _FakeRequest:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload

    def execute(self) -> dict[str, Any]:
        return self._payload


class FakeGmailService:
    """Stub offline do resource `googleapiclient` para Gmail API v1."""

    def __init__(
        self,
        *,
        messages: dict[str, dict[str, Any]],
        list_ids: list[str] | None = None,
        history_response: dict[str, Any] | None = None,
        profile_history_id: str = "9000",
    ) -> None:
        self._messages = messages
        self._list_ids = list_ids if list_ids is not None else list(messages.keys())
        self._history_response = history_response or {
            "history": [],
            "historyId": profile_history_id,
        }
        self._profile_history_id = profile_history_id
        self.list_calls: list[dict[str, Any]] = []
        self.history_calls: list[dict[str, Any]] = []
        self.get_calls: list[dict[str, Any]] = []

    def users(self) -> FakeGmailService:
        return self

    def getProfile(self, **kwargs: Any) -> _FakeRequest:  # noqa: N802
        return _FakeRequest({"historyId": self._profile_history_id})

    def messages(self) -> _FakeMessagesResource:
        return _FakeMessagesResource(self)

    def history(self) -> _FakeHistoryResource:
        return _FakeHistoryResource(self)


class _FakeMessagesResource:
    def __init__(self, root: FakeGmailService) -> None:
        self._root = root

    def list(self, **kwargs: Any) -> _FakeRequest:
        self._root.list_calls.append(kwargs)
        max_results = int(kwargs.get("maxResults", len(self._root._list_ids)))
        ids = self._root._list_ids[:max_results]
        return _FakeRequest({"messages": [{"id": msg_id} for msg_id in ids]})

    def get(self, **kwargs: Any) -> _FakeRequest:
        self._root.get_calls.append(kwargs)
        return _FakeRequest(self._root._messages[kwargs["id"]])


class _FakeHistoryResource:
    def __init__(self, root: FakeGmailService) -> None:
        self._root = root

    def list(self, **kwargs: Any) -> _FakeRequest:
        self._root.history_calls.append(kwargs)
        return _FakeRequest(self._root._history_response)


@pytest.mark.unit
def test_imap_client_reads_env_vars_and_decodes_mime_messages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ImapGmailClient lê env vars, decodifica cabeçalhos UTF-8/HTML e atualiza last_uid."""
    monkeypatch.setenv("GMAIL_IMAP_USER", "alex@example.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "app-secret-123")

    fake_conn = FakeImapConnection(
        {
            "101": _build_raw_mime(
                sender="Recrutamento Acme <no-reply@us.greenhouse-mail.io>",
                subject="Convite: Entrevista Técnica na Acme Cloud",
                message_id="<imap-101@greenhouse-mail.io>",
                plain_body="Olá Alex, vamos agendar sua entrevista técnica.",
                html_body="<p>Olá Alex, vamos agendar sua <b>entrevista técnica</b>.</p>",
            ),
            "102": _build_raw_mime(
                sender="CloudScale <no-reply@hire.lever.co>",
                subject="Technical Assessment",
                message_id="<imap-102@hire.lever.co>",
                html_body="<html><body><style>.x{color:red}</style><p>Complete the "
                "take-home coding challenge.</p></body></html>",
            ),
        }
    )

    recorded_connect: list[tuple[str, int]] = []

    def factory(host: str, port: int) -> FakeImapConnection:
        recorded_connect.append((host, port))
        return fake_conn

    client = ImapGmailClient(imap_factory=factory)
    assert isinstance(client, EmailClient)

    messages, updated = client.fetch_new_messages(SyncCheckpoint(), limit=50)

    assert recorded_connect == [("imap.gmail.com", 993)]
    assert fake_conn.logged_in == ("alex@example.com", "app-secret-123")
    assert fake_conn.selected == ("INBOX", True)
    assert fake_conn.search_queries == ["ALL"]
    assert fake_conn.closed is True
    assert fake_conn.logged_out is True

    assert len(messages) == 2
    assert messages[0].uid == "101"
    assert messages[0].message_id == "<imap-101@greenhouse-mail.io>"
    assert messages[0].subject == "Convite: Entrevista Técnica na Acme Cloud"
    assert "entrevista técnica" in messages[0].body
    assert messages[1].uid == "102"
    assert "take-home coding challenge" in messages[1].body
    assert "color:red" not in messages[1].body

    assert updated.last_uid == "102"
    assert updated.updated_at is not None


@pytest.mark.unit
def test_imap_client_filters_strictly_greater_uids_and_respects_limit() -> None:
    """Filtra UIDs estritamente maiores que last_uid (contornando quirk N:* do IMAP)."""
    fake_conn = FakeImapConnection(
        messages_by_uid={
            "105": _build_raw_mime(
                sender="old@greenhouse.io",
                subject="Old message",
                message_id="<old-105@greenhouse.io>",
                plain_body="Already processed",
            ),
            "106": _build_raw_mime(
                sender="new1@greenhouse.io",
                subject="New 106",
                message_id="<new-106@greenhouse.io>",
                plain_body="First new message",
            ),
            "107": _build_raw_mime(
                sender="new2@greenhouse.io",
                subject="New 107",
                message_id="<new-107@greenhouse.io>",
                plain_body="Second new message",
            ),
        },
        # Simula servidor IMAP retornando também o UID 105 na busca UID 106:*
        search_uids=["105", "106", "107"],
    )

    client = ImapGmailClient(
        username="alex@example.com",
        app_password="secret",
        imap_factory=lambda _h, _p: fake_conn,
    )

    messages, updated = client.fetch_new_messages(SyncCheckpoint(last_uid="105"), limit=1)

    assert fake_conn.search_queries == ["UID 106:*"]
    assert fake_conn.fetched_uids == ["106"]
    assert [m.uid for m in messages] == ["106"]
    assert updated.last_uid == "106"


@pytest.mark.unit
def test_imap_client_no_new_uids_preserves_checkpoint() -> None:
    """Quando o servidor retorna apenas o UID já processado, preserva last_uid sem buscar corpo."""
    fake_conn = FakeImapConnection(
        messages_by_uid={},
        search_uids=["105"],
    )

    client = ImapGmailClient(
        username="alex@example.com",
        app_password="secret",
        imap_factory=lambda _h, _p: fake_conn,
    )

    messages, updated = client.fetch_new_messages(SyncCheckpoint(last_uid="105"), limit=10)

    assert messages == []
    assert fake_conn.fetched_uids == []
    assert updated.last_uid == "105"
    assert fake_conn.closed is True
    assert fake_conn.logged_out is True


@pytest.mark.unit
def test_imap_client_closes_and_logs_out_on_fetch_error() -> None:
    """Garante close() e logout() em try/finally mesmo quando ocorre erro no fetch."""
    fake_conn = FakeImapConnection(
        messages_by_uid={
            "200": _build_raw_mime(
                sender="a@greenhouse.io",
                subject="Fail",
                message_id="<fail-200@greenhouse.io>",
                plain_body="body",
            )
        },
        fail_on_fetch_uid="200",
    )

    client = ImapGmailClient(
        username="alex@example.com",
        app_password="secret",
        imap_factory=lambda _h, _p: fake_conn,
    )

    with pytest.raises(RuntimeError, match="Erro simulado ao buscar UID 200"):
        client.fetch_new_messages(SyncCheckpoint())

    assert fake_conn.closed is True
    assert fake_conn.logged_out is True


@pytest.mark.unit
def test_imap_client_missing_credentials_raises_value_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sem credenciais explícitas nem variáveis de ambiente, falha antes de conectar."""
    monkeypatch.delenv("GMAIL_IMAP_USER", raising=False)
    monkeypatch.delenv("GMAIL_APP_PASSWORD", raising=False)

    called = False

    def factory(_h: str, _p: int) -> Any:
        nonlocal called
        called = True
        return FakeImapConnection({})

    client = ImapGmailClient(imap_factory=factory)
    with pytest.raises(ValueError, match="GMAIL_IMAP_USER"):
        client.fetch_new_messages(SyncCheckpoint())

    assert called is False


@pytest.mark.unit
def test_gmail_api_client_initial_sync_decodes_base64url_and_sets_history_id() -> None:
    """Primeira sync via Gmail API usa messages().list(), decodifica base64url e salva historyId."""
    service = FakeGmailService(
        messages={
            "gm-1": {
                "id": "gm-1",
                "historyId": "5001",
                "snippet": "Interview invitation for Backend role",
                "payload": {
                    "headers": [
                        {"name": "From", "value": "Acme <no-reply@us.greenhouse-mail.io>"},
                        {"name": "Subject", "value": "Interview Invitation"},
                        {"name": "Date", "value": "Mon, 14 Dec 2026 12:00:00 +0000"},
                        {"name": "Message-ID", "value": "<gm-1@greenhouse-mail.io>"},
                    ],
                    "mimeType": "multipart/alternative",
                    "parts": [
                        {
                            "mimeType": "text/plain",
                            "body": {
                                "data": _b64url_no_padding(
                                    "Olá! Convidamos você para entrevista inicial."
                                )
                            },
                        },
                        {
                            "mimeType": "text/html",
                            "body": {"data": _b64url_no_padding("<p>HTML version</p>")},
                        },
                    ],
                },
            },
            "gm-2": {
                "id": "gm-2",
                "historyId": "5005",
                "snippet": "",
                "payload": {
                    "headers": [
                        {"name": "From", "value": "Gupy <nao-responda@gupy.io>"},
                        {"name": "Subject", "value": "Atualização"},
                        {"name": "Date", "value": "Tue, 15 Dec 2026 09:00:00 -0300"},
                    ],
                    "mimeType": "text/html",
                    "body": {
                        "data": _b64url_no_padding(
                            "<div><p>Recebemos sua candidatura com sucesso.</p></div>"
                        )
                    },
                },
            },
        },
        profile_history_id="5005",
    )

    client = GmailApiClient(service=service, query="newer_than:7d")
    assert isinstance(client, EmailClient)

    messages, updated = client.fetch_new_messages(SyncCheckpoint(), limit=20)

    assert len(service.list_calls) == 1
    assert service.list_calls[0]["userId"] == "me"
    assert service.list_calls[0]["q"] == "newer_than:7d"
    assert service.list_calls[0]["maxResults"] == 20
    assert service.history_calls == []

    assert len(messages) == 2
    assert messages[0].message_id == "<gm-1@greenhouse-mail.io>"
    assert messages[0].uid is None
    assert "entrevista inicial" in messages[0].body
    assert messages[1].message_id == "gm-2"
    assert "Recebemos sua candidatura com sucesso." in messages[1].body
    assert "Recebemos sua candidatura" in messages[1].snippet

    assert updated.last_history_id == "5005"
    assert updated.updated_at is not None


@pytest.mark.unit
def test_gmail_api_client_incremental_sync_uses_history_list_and_deduplicates() -> None:
    """Sync incremental com last_history_id chama users().history().list() sem duplicatas."""
    service = FakeGmailService(
        messages={
            "gm-10": {
                "id": "gm-10",
                "historyId": "6010",
                "snippet": "Technical interview invite",
                "payload": {
                    "headers": [
                        {"name": "From", "value": "Acme <recruiting@acmecloud.example.com>"},
                        {"name": "Subject", "value": "Technical Interview"},
                        {"name": "Date", "value": "Tue, 15 Dec 2026 14:00:00 +0000"},
                        {"name": "Message-ID", "value": "<gm-10@acmecloud.example.com>"},
                    ],
                    "mimeType": "text/plain",
                    "body": {
                        "data": _b64url_no_padding("Let's schedule your technical interview.")
                    },
                },
            }
        },
        history_response={
            "history": [
                {"id": "6008", "messagesAdded": [{"message": {"id": "gm-10"}}]},
                {"id": "6010", "messagesAdded": [{"message": {"id": "gm-10"}}]},
            ],
            "historyId": "6012",
        },
    )

    client = GmailApiClient(service=service)
    messages, updated = client.fetch_new_messages(SyncCheckpoint(last_history_id="6000"), limit=10)

    assert service.list_calls == []
    assert len(service.history_calls) == 1
    assert service.history_calls[0]["startHistoryId"] == "6000"
    assert len(service.get_calls) == 1
    assert len(messages) == 1
    assert messages[0].message_id == "<gm-10@acmecloud.example.com>"
    assert updated.last_history_id == "6012"


@pytest.mark.unit
def test_gmail_api_client_empty_history_preserves_checkpoint() -> None:
    """Quando history().list() não traz novas mensagens, retorna vazio e preserva historyId."""
    service = FakeGmailService(
        messages={},
        history_response={"historyId": "6012"},
    )
    client = GmailApiClient(service=service)
    messages, updated = client.fetch_new_messages(SyncCheckpoint(last_history_id="6012"), limit=10)

    assert messages == []
    assert updated.last_history_id == "6012"


@pytest.mark.unit
def test_gmail_api_client_without_service_raises_clear_runtime_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sem service injetado e sem dependências/token OAuth disponíveis, falha com RuntimeError."""
    client = GmailApiClient(service=None)

    def _missing_import(_name: str, *_args: Any, **_kwargs: Any) -> Any:
        raise ImportError("No module named 'googleapiclient'")

    monkeypatch.setattr("builtins.__import__", _missing_import)

    with pytest.raises(RuntimeError, match="google-api-python-client"):
        client.fetch_new_messages(SyncCheckpoint())


@pytest.mark.unit
def test_email_sync_public_exports() -> None:
    """Pacote cv_copilot.email_sync exporta exatamente toda a API pública contratada."""
    expected_exports = {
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
    }

    assert expected_exports.issubset(set(email_sync.__all__))
    for name in expected_exports:
        assert hasattr(email_sync, name)
