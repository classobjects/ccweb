# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Email verification by a mailed link, and the link's address."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

import pytest
from app import security
from app.config import settings
from app.mail import shop_link
from app.models import OutboundMail, User
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

REGISTRATION = {"email": "buyer@example.com", "password": "longenough"}
REFUSAL = "This link has expired or is not valid. Request a new one from your account."


def _register(client: TestClient) -> None:
    assert client.post("/api/auth/register", json=REGISTRATION).status_code == 201


def _mail_token(db: Session) -> str:
    """The token in the link of the newest queued mail."""
    mail = db.scalars(select(OutboundMail).order_by(OutboundMail.id.desc())).first()
    assert mail is not None
    found = re.search(r"/verify-email\?token=(\S+)", mail.body)
    assert found is not None
    return found.group(1)


def _user(db: Session) -> User:
    return db.scalars(select(User).where(User.email == REGISTRATION["email"])).one()


def test_registering_queues_a_verification_mail(
    client: TestClient, db: Session
) -> None:
    _register(client)
    mail = db.scalars(select(OutboundMail)).one()
    assert mail.to_address == "buyer@example.com"
    assert mail.subject == "Confirm your email for Class Objects"
    assert shop_link("/verify-email?token=") in mail.body
    assert "48 hours" in mail.body
    assert _user(db).email_verified is False


def test_the_link_verifies_the_account(client: TestClient, db: Session) -> None:
    _register(client)
    response = client.post("/api/auth/verify-email", json={"token": _mail_token(db)})
    assert response.status_code == 200
    assert response.json()["email_verified"] is True
    assert _user(db).email_verified_at is not None


def test_verifying_twice_keeps_the_first_time(client: TestClient, db: Session) -> None:
    _register(client)
    token = _mail_token(db)
    client.post("/api/auth/verify-email", json={"token": token})
    first = _user(db).email_verified_at
    again = client.post("/api/auth/verify-email", json={"token": token})
    assert again.status_code == 200
    assert _user(db).email_verified_at == first


def test_an_expired_link_is_refused(client: TestClient, db: Session) -> None:
    _register(client)
    user = _user(db)
    expired = security._create_token(
        str(user.id),
        "verify_email",
        timedelta(seconds=-1),
        user.token_version,
        {"em": user.email},
    )
    response = client.post("/api/auth/verify-email", json={"token": expired})
    assert response.status_code == 400
    assert response.json() == {"detail": REFUSAL}
    assert _user(db).email_verified is False


def test_an_access_token_is_not_a_verification_link(
    client: TestClient, db: Session
) -> None:
    _register(client)
    user = _user(db)
    token = security.create_access_token(user.id, user.token_version)
    response = client.post("/api/auth/verify-email", json={"token": token})
    assert response.status_code == 400
    assert response.json() == {"detail": REFUSAL}


def test_a_link_for_an_old_address_is_refused(client: TestClient, db: Session) -> None:
    _register(client)
    token = _mail_token(db)
    user = _user(db)
    user.email = "other@example.com"
    db.commit()
    response = client.post("/api/auth/verify-email", json={"token": token})
    assert response.status_code == 400
    assert response.json() == {"detail": REFUSAL}
    assert user.email_verified is False


def test_resend_is_throttled(client: TestClient, db: Session) -> None:
    _register(client)
    login = client.post(
        "/api/auth/login",
        data={"username": REGISTRATION["email"], "password": REGISTRATION["password"]},
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    for _ in range(3):
        assert (
            client.post("/api/auth/verify-email/resend", headers=headers).status_code
            == 204
        )
    assert (
        client.post("/api/auth/verify-email/resend", headers=headers).status_code == 429
    )
    # The registration's mail and three resends.
    assert len(db.scalars(select(OutboundMail)).all()) == 4


def test_resend_needs_a_signed_in_user(client: TestClient) -> None:
    assert client.post("/api/auth/verify-email/resend").status_code == 401


def test_me_reports_verified(client: TestClient, db: Session) -> None:
    _register(client)
    login = client.post(
        "/api/auth/login",
        data={"username": REGISTRATION["email"], "password": REGISTRATION["password"]},
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert client.get("/api/auth/me", headers=headers).json()["email_verified"] is False
    _user(db).email_verified_at = datetime.now(UTC)
    db.commit()
    assert client.get("/api/auth/me", headers=headers).json()["email_verified"] is True


def test_shop_link_uses_the_site_domain(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ccweb_site_domain", "shop.example.com")
    assert shop_link("/verify-email?token=x") == (
        "https://shop.example.com/verify-email?token=x"
    )


def test_shop_link_falls_back_to_the_first_cors_origin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "ccweb_site_domain", "")
    monkeypatch.setattr(settings, "cors_origins", ["http://localhost:5173", "http://x"])
    assert shop_link("/a") == "http://localhost:5173/a"
