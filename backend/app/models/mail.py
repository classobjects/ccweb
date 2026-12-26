# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The mail outbox: messages written in a request, sent afterwards.

A request that must tell someone something (a verification link, a receipt)
writes a row here in the same transaction as the change it reports, so the
message exists exactly when the change does. A sender reads the unsent rows
and mails them, retrying a failure later.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, utcnow

__all__ = ["OutboundMail"]


class OutboundMail(Base):
    """One message waiting to be sent, or already sent."""

    __tablename__ = "outbound_mail"

    id: Mapped[int] = mapped_column(primary_key=True)
    to_address: Mapped[str] = mapped_column(String(255), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    #: The customer a notice to the owner names, so that deleting their data
    #: deletes it too; null on mail that names no customer.
    about_customer_id: Mapped[int | None] = mapped_column(
        ForeignKey("customer.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        server_default=text("now()"),
        nullable=False,
    )
    #: Not before this moment; pushed later after each failed attempt.
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        server_default=text("now()"),
        nullable=False,
    )
    attempts: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    #: Set once, when the mail server accepted the message.
    sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    #: Why the latest attempt failed, for the owner to read.
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        # The sender asks only for what is unsent and due, so the index
        # leaves out everything already sent.
        Index(
            "ix_outbound_mail_unsent",
            "next_attempt_at",
            postgresql_where=text("sent_at IS NULL"),
        ),
    )
