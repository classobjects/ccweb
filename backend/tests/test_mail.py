# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The mail outbox: queued in a transaction, sent after commit, retried on failure."""

from __future__ import annotations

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


def test_no_smtp_host_starts_no_sender(
    db: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mail.settings, "smtp_host", None)
    row = _queue_at(db, NOW - timedelta(days=1))
    # A second startup under the same settings: nothing sends the row.
    with TestClient(client.app):
        pass
    assert row.sent_at is None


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
