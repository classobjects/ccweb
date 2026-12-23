# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""SHOP_TAX_EXEMPT_KINDS: parsed from the environment, checked at start-up."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from app import shop_settings_check
from app.config import Settings, settings
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session


def _provide(db: Session) -> object:
    return lambda: db


def test_an_unknown_exempt_kind_stops_startup(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        shop_settings_check.settings, "shop_tax_exempt_kinds", ["bullon"]
    )
    with pytest.raises(RuntimeError, match="bullon"):
        shop_settings_check.check_at_startup(_provide(db))  # type: ignore[arg-type]


def test_known_exempt_kinds_start(db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        shop_settings_check.settings, "shop_tax_exempt_kinds", ["bullion", "coin"]
    )
    shop_settings_check.check_at_startup(_provide(db))  # type: ignore[arg-type]


def test_nothing_exempt_needs_no_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shop_settings_check.settings, "shop_tax_exempt_kinds", [])

    def unused() -> Iterator[Session]:
        raise AssertionError("no session needed")
        yield  # pragma: no cover

    shop_settings_check.check_at_startup(unused)


def test_an_unreachable_database_logs_and_lets_the_api_start(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(shop_settings_check.settings, "shop_tax_exempt_kinds", ["coin"])

    def unreachable() -> Iterator[Session]:
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))
        yield  # pragma: no cover

    shop_settings_check.check_at_startup(unreachable)
    assert "tax-exempt kinds not checked" in caplog.text


def test_comma_separated_env_is_parsed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SHOP_TAX_EXEMPT_KINDS", "bullion, coin")
    config = Settings(_env_file=None, jwt_secret="k" * 32)
    assert config.shop_tax_exempt_kinds == ["bullion", "coin"]


def test_the_tax_state_is_two_letters_uppercased() -> None:
    assert (
        Settings(
            _env_file=None, jwt_secret="k" * 32, shop_tax_state="ct"
        ).shop_tax_state
        == "CT"
    )
    with pytest.raises(ValueError, match="shop_tax_state"):
        Settings(_env_file=None, jwt_secret="k" * 32, shop_tax_state="Connecticut")


def test_a_client_id_without_a_secret_stops_startup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shop_settings_check.settings, "paypal_client_id", "an-id")
    monkeypatch.setattr(shop_settings_check.settings, "paypal_client_secret", None)
    with pytest.raises(RuntimeError, match="PAYPAL_CLIENT_SECRET"):
        shop_settings_check.check_at_startup(lambda: None)


def test_a_secret_without_a_client_id_stops_startup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shop_settings_check.settings, "paypal_client_id", None)
    monkeypatch.setattr(shop_settings_check.settings, "paypal_client_secret", "s")
    with pytest.raises(RuntimeError, match="PAYPAL_CLIENT_ID"):
        shop_settings_check.check_at_startup(lambda: None)


def test_payments_off_by_default() -> None:
    config = Settings(_env_file=None, jwt_secret="k" * 32)
    assert config.payments_on is False
    assert config.paypal_env == "sandbox"
    assert config.shop_payment_timeout == 30
    assert Settings(
        _env_file=None, jwt_secret="k" * 32, paypal_client_id="an-id"
    ).payments_on


def test_a_missing_webhook_id_is_logged_not_fatal(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(shop_settings_check.settings, "paypal_client_id", "an-id")
    monkeypatch.setattr(shop_settings_check.settings, "paypal_client_secret", "s")
    monkeypatch.setattr(shop_settings_check.settings, "paypal_webhook_id", None)
    monkeypatch.setattr(shop_settings_check.settings, "shop_tax_exempt_kinds", [])
    shop_settings_check.check_at_startup(lambda: None)
    assert "PAYPAL_WEBHOOK_ID" in caplog.text


def test_every_shop_setting_defaults_to_charging_nothing() -> None:
    config = Settings(_env_file=None, jwt_secret="k" * 32)
    assert config.shop_shipping_flat == 0
    assert config.shop_usps_insurance is False
    assert config.shop_tax_state is None
    assert config.shop_tax_rate == 0
    assert config.shop_tax_exempt_kinds == []
    assert config.shop_owner_email is None


@pytest.mark.parametrize("missing", ["client_id", "client_secret", "runame"])
def test_ebay_settings_come_together(
    monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    """Two of eBay's three settings stop the start, naming the third."""
    for name in ("client_id", "client_secret", "runame"):
        value = None if name == missing else "value"
        monkeypatch.setattr(settings, f"ebay_{name}", value)
    with pytest.raises(RuntimeError, match=f"EBAY_{missing.upper()} not set"):
        shop_settings_check.check_at_startup(lambda: None)


def test_ebay_verification_token_has_ebays_length() -> None:
    """32 to 80 characters, as eBay requires."""
    with pytest.raises(ValueError, match="ebay_verification_token"):
        Settings(_env_file=None, jwt_secret="k" * 32, ebay_verification_token="short")
