# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Marketplace settings, and the sealing of the tokens kept in the database."""

from __future__ import annotations

from decimal import Decimal

import pytest
from app import shop_settings_check
from app.config import Settings
from app.marketplaces import sealing
from cryptography.fernet import Fernet


def _config(
    market_token_key: str | None = None,
    market_price_divisor: Decimal = Decimal("0.85"),
) -> Settings:
    """Settings that read no .env file."""
    return Settings(
        _env_file=None,
        jwt_secret="k" * 32,
        market_token_key=market_token_key,
        market_price_divisor=market_price_divisor,
    )


def _key() -> str:
    return Fernet.generate_key().decode()


def test_seal_round_trip() -> None:
    config = _config(market_token_key=_key())
    sealed = sealing.seal("tok", config=config)
    assert sealed != "tok"
    assert sealing.unseal(sealed, config=config) == "tok"


def test_unseal_wrong_key_raises_seal_error_without_text() -> None:
    sealed = sealing.seal("secret-token-text", config=_config(market_token_key=_key()))
    other = _config(market_token_key=_key())
    with pytest.raises(sealing.SealError) as caught:
        sealing.unseal(sealed, config=other)
    message = str(caught.value)
    assert message == "stored marketplace token could not be read"
    assert "secret-token-text" not in message
    assert sealed[:12] not in message


def test_seal_without_key_refuses() -> None:
    config = _config()
    with pytest.raises(sealing.SealError):
        sealing.seal("tok", config=config)
    with pytest.raises(sealing.SealError):
        sealing.unseal("anything", config=config)


def test_a_malformed_key_is_a_seal_error() -> None:
    config = _config(market_token_key="not-a-fernet-key")
    with pytest.raises(sealing.SealError):
        sealing.seal("tok", config=config)


def test_divisor_bounds() -> None:
    for bad in ("0.49", "1.01"):
        with pytest.raises(ValueError, match="market_price_divisor"):
            _config(market_price_divisor=Decimal(bad))
    assert _config().market_price_divisor == Decimal("0.85")
    for good in ("0.5", "1"):
        assert _config(
            market_price_divisor=Decimal(good)
        ).market_price_divisor == Decimal(good)


def test_check_minutes_default_and_bounds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MARKET_CHECK_MINUTES", raising=False)
    assert _config().market_check_minutes == 5
    for bad in ("0", "61"):
        monkeypatch.setenv("MARKET_CHECK_MINUTES", bad)
        with pytest.raises(ValueError, match="market_check_minutes"):
            _config()
    for good in ("1", "60"):
        monkeypatch.setenv("MARKET_CHECK_MINUTES", good)
        assert _config().market_check_minutes == int(good)


def test_a_malformed_token_key_stops_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        shop_settings_check.settings, "market_token_key", "bad-key-text"
    )
    with pytest.raises(RuntimeError, match="MARKET_TOKEN_KEY") as caught:
        shop_settings_check.check_at_startup(lambda: None)
    assert "bad-key-text" not in str(caught.value)


def test_a_valid_token_key_starts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shop_settings_check.settings, "market_token_key", _key())
    shop_settings_check.check_at_startup(lambda: None)


def test_marketplaces_on_follows_the_key() -> None:
    assert _config().marketplaces_on is False
    assert _config(market_token_key=_key()).marketplaces_on is True


def test_etsy_keys_paired(monkeypatch: pytest.MonkeyPatch) -> None:
    live = shop_settings_check.settings
    monkeypatch.setattr(live, "etsy_api_key", "a-key")
    monkeypatch.setattr(live, "etsy_shared_secret", None)
    with pytest.raises(RuntimeError, match="ETSY_SHARED_SECRET"):
        shop_settings_check.check_at_startup(lambda: None)
    monkeypatch.setattr(live, "etsy_api_key", None)
    monkeypatch.setattr(live, "etsy_shared_secret", "s")
    with pytest.raises(RuntimeError, match="ETSY_API_KEY"):
        shop_settings_check.check_at_startup(lambda: None)
