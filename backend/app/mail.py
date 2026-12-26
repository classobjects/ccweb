# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Outgoing mail: an outbox written in the caller's transaction, sent after commit.

A message is a row (`OutboundMail`) added by `queue_mail` in the same
transaction as whatever caused it, so a rolled-back order sends nothing and a
committed one cannot lose its mail. A background task (`run_sender`) sends the
rows that are due; a failed send is retried later, with a growing wait.
"""

from __future__ import annotations

import asyncio
import logging
import smtplib
import ssl
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import Settings, settings
from .media_check import startup_session
from .models import OutboundMail

__all__ = ["queue_mail", "run_sender", "send_due", "shop_link", "smtp_transport"]

_log = logging.getLogger(__name__)

#: The most one pass sends, so a backlog never holds the loop for long.
BATCH_SIZE = 50
#: Seconds between passes.
SEND_INTERVAL_SECONDS = 30
#: A failed message waits 2**attempts minutes, but never longer than this.
MAX_BACKOFF = timedelta(hours=6)


def shop_link(path: str) -> str:
    """An absolute address on the shop, for a link in a mail.

    The public domain (`CCWEB_SITE_DOMAIN`), over https; with none set, as in
    development, the first allowed browser origin -- the dev server's.
    """
    domain = settings.ccweb_site_domain
    if domain:
        return f"https://{domain}{path}"
    return f"{settings.cors_origins[0]}{path}"


def queue_mail(
    db: Session,
    to: str,
    subject: str,
    body: str,
    *,
    about_customer_id: int | None = None,
) -> OutboundMail:
    """Add a message to the outbox. Never commits: the caller's transaction owns it.

    `about_customer_id` is the customer a notice to the owner names; the
    notice is deleted with that customer's data.
    """
    mail = OutboundMail(
        to_address=to,
        subject=subject,
        body=body,
        about_customer_id=about_customer_id,
    )
    db.add(mail)
    return mail


def send_due(
    db: Session, transport: Callable[[EmailMessage], None], *, now: datetime
) -> int:
    """Send the unsent messages due at `now`, oldest first; return how many went.

    Commits after each message, so one that fails leaves the others' outcomes
    recorded. A failure records its error and the time of the next attempt.
    Delivery is at-least-once: a commit failing after a send resends it next pass.
    """
    due = db.scalars(
        select(OutboundMail)
        .where(OutboundMail.sent_at.is_(None), OutboundMail.next_attempt_at <= now)
        .order_by(OutboundMail.next_attempt_at, OutboundMail.id)
        .limit(BATCH_SIZE)
    ).all()
    sent = 0
    for mail in due:
        try:
            sent += _attempt(db, mail, transport, now)
        except Exception:
            # Whatever went wrong with this one row must not stop the rest.
            db.rollback()
            _log.exception("mail %s could not be processed", mail.id)
    return sent


def _attempt(
    db: Session,
    mail: OutboundMail,
    transport: Callable[[EmailMessage], None],
    now: datetime,
) -> int:
    """Send one message and record the outcome; 1 if it went, else 0."""
    message = EmailMessage()
    message["To"] = mail.to_address
    message["Subject"] = mail.subject
    message.set_content(mail.body)
    try:
        transport(message)
    except Exception as exc:
        mail.attempts += 1
        mail.last_error = str(exc)[:1000]
        # The exponent is clamped first: 2**attempts overflows a timedelta
        # after about 50 attempts, and 2**9 minutes already exceeds the cap.
        mail.next_attempt_at = now + min(
            timedelta(minutes=2 ** min(mail.attempts, 9)), MAX_BACKOFF
        )
        _log.warning("mail %s to %s failed: %s", mail.id, mail.to_address, exc)
        sent = 0
    else:
        mail.sent_at = now
        sent = 1
    db.commit()
    return sent


def smtp_transport(config: Settings) -> Callable[[EmailMessage], None]:
    """A sender over SMTP with STARTTLS, logging in when a username is set."""

    def send(message: EmailMessage) -> None:
        assert config.smtp_host and config.mail_from
        if "From" in message:
            del message["From"]
        message["From"] = config.mail_from
        with smtplib.SMTP(config.smtp_host, config.smtp_port, timeout=30) as server:
            server.ehlo()
            # A verifying context: the certificate and its host name are checked.
            server.starttls(context=ssl.create_default_context())
            server.ehlo()
            if config.smtp_username:
                server.login(config.smtp_username, config.smtp_password or "")
            server.send_message(message)

    return send


def _send_pass(provide: Callable[[], object], transport: Callable[..., None]) -> None:
    """One pass on its own session, at the real time."""
    with startup_session(provide) as db:
        send_due(db, transport, now=datetime.now(UTC))


async def run_sender(provide: Callable[[], object]) -> None:
    """Send due mail every `SEND_INTERVAL_SECONDS` until cancelled.

    A pass that fails (the database down, say) is logged and tried again.
    """
    transport = smtp_transport(settings)
    while True:
        try:
            await asyncio.to_thread(_send_pass, provide, transport)
        except Exception:
            _log.exception("mail sender pass failed")
        await asyncio.sleep(SEND_INTERVAL_SECONDS)
