# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The mail outbox: queued in a transaction, sent after commit, retried on failure."""

from __future__ import annotations

import asyncio
import contextlib
import ssl
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage

import pytest
from app import mail
from app.config import Settings
from app.models import OutboundMail
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


def _count(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(OutboundMail)) or 0


def _failing(message: EmailMessage) -> None:
    raise OSError("connection refused")


def test_queued_mail_is_part_of_the_transaction(db: Session) -> None:
    mail.queue_mail(db, "a@example.com", "Hi", "Body")
    db.rollback()
    assert _count(db) == 0


def test_due_mail_is_sent_once(db: Session) -> None:
    _queue_at(db, NOW)
    sent: list[EmailMessage] = []
    assert mail.send_due(db, sent.append, now=NOW + timedelta(seconds=1)) == 1
    assert mail.send_due(db, sent.append, now=NOW + timedelta(seconds=2)) == 0
    assert len(sent) == 1
    assert sent[0]["To"] == "a@example.com"
    assert sent[0]["Subject"] == "Hi"
    assert sent[0].get_content().strip() == "Body"


def _queue_at(db: Session, when: datetime) -> OutboundMail:
    row = mail.queue_mail(db, "a@example.com", "Hi", "Body")
    row.next_attempt_at = when
    db.flush()
    return row


def test_a_failed_send_is_retried_later(db: Session) -> None:
    row = _queue_at(db, NOW)
    sent: list[EmailMessage] = []
    assert mail.send_due(db, _failing, now=NOW) == 0
    assert row.sent_at is None
    assert row.attempts == 1
    assert row.next_attempt_at == NOW + timedelta(minutes=2)
    assert "connection refused" in (row.last_error or "")
    assert mail.send_due(db, sent.append, now=NOW + timedelta(minutes=1)) == 0
    assert mail.send_due(db, sent.append, now=NOW + timedelta(minutes=2)) == 1
    assert row.sent_at is not None


def test_backoff_is_capped_at_six_hours(db: Session) -> None:
    row = _queue_at(db, NOW)
    row.attempts = 20
    db.flush()
    mail.send_due(db, _failing, now=NOW)
    assert row.attempts == 21
    assert row.next_attempt_at == NOW + timedelta(hours=6)


def test_a_very_old_failure_does_not_wedge_the_batch(db: Session) -> None:
    stuck = _queue_at(db, NOW)
    stuck.attempts = 60
    later = _queue_at(db, NOW + timedelta(seconds=1))
    calls: list[EmailMessage] = []

    def transport(message: EmailMessage) -> None:
        calls.append(message)
        if len(calls) == 1:
            raise OSError("down")

    # The first message fails (attempts 60 -> 61), the second is still sent.
    assert mail.send_due(db, transport, now=NOW + timedelta(seconds=1)) == 1
    assert stuck.attempts == 61
    assert stuck.next_attempt_at == NOW + timedelta(seconds=1) + timedelta(hours=6)
    assert later.sent_at is not None


def _recording_sender(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[list[object], list[object]]:
    """Replace `run_sender` with a recorder; return (started, cancelled)."""
    started: list[object] = []
    cancelled: list[object] = []

    async def fake(provide: object) -> None:
        started.append(provide)
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            cancelled.append(provide)
            raise

    monkeypatch.setattr(mail, "run_sender", fake)
    return started, cancelled


def test_no_smtp_host_starts_no_sender(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    started, _ = _recording_sender(monkeypatch)
    monkeypatch.setattr(mail.settings, "smtp_host", None)
    with TestClient(client.app):
        pass
    assert started == []


def test_an_smtp_host_starts_the_sender_and_shutdown_cancels_it(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    started, cancelled = _recording_sender(monkeypatch)
    monkeypatch.setattr(mail.settings, "smtp_host", "mail.example.com")
    monkeypatch.setattr(mail.settings, "mail_from", "shop@example.com")
    with TestClient(client.app):
        assert len(started) == 1
    assert len(cancelled) == 1


def test_the_sender_loop_survives_a_failed_pass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    passes: list[int] = []

    def flaky(provide: object, transport: object) -> None:
        passes.append(1)
        if len(passes) == 1:
            raise RuntimeError("database down")

    monkeypatch.setattr(mail, "_send_pass", flaky)
    monkeypatch.setattr(mail, "SEND_INTERVAL_SECONDS", 0.01)
    monkeypatch.setattr(mail.settings, "smtp_host", "mail.example.com")
    monkeypatch.setattr(mail.settings, "mail_from", "shop@example.com")

    async def run() -> None:
        task = asyncio.create_task(mail.run_sender(lambda: None))
        for _ in range(200):
            if len(passes) >= 2:
                break
            await asyncio.sleep(0.01)
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    asyncio.run(run())
    assert len(passes) >= 2


def test_the_smtp_transport_verifies_the_certificate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, object] = {}

    class FakeSMTP:
        def __init__(self, host: str, port: int, timeout: int) -> None:
            seen["address"] = (host, port)

        def __enter__(self) -> FakeSMTP:
            return self

        def __exit__(self, *exc: object) -> None:
            return None

        def ehlo(self) -> None:
            return None

        def starttls(self, *, context: ssl.SSLContext) -> None:
            seen["context"] = context

        def login(self, user: str, password: str) -> None:
            seen["login"] = (user, password)

        def send_message(self, message: EmailMessage) -> None:
            seen["from"] = message["From"]

    monkeypatch.setattr(mail.smtplib, "SMTP", FakeSMTP)
    config = Settings(
        _env_file=None,
        jwt_secret="k" * 32,
        smtp_host="mail.example.com",
        mail_from="shop@example.com",
        smtp_username="u",
        smtp_password="p",
    )
    message = EmailMessage()
    message["To"] = "a@example.com"
    mail.smtp_transport(config)(message)
    context = seen["context"]
    assert isinstance(context, ssl.SSLContext)
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname
    assert seen["address"] == ("mail.example.com", 587)
    assert seen["login"] == ("u", "p")
    assert seen["from"] == "shop@example.com"


def test_mail_from_required_with_smtp_host() -> None:
    with pytest.raises(ValueError, match="MAIL_FROM"):
        Settings(_env_file=None, jwt_secret="k" * 32, smtp_host="mail.example.com")
    config = Settings(
        _env_file=None,
        jwt_secret="k" * 32,
        smtp_host="mail.example.com",
        mail_from="shop@example.com",
    )
    assert config.smtp_port == 587
