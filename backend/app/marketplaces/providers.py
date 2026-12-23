# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The marketplaces ccweb can connect to, and what differs between them.

`PROVIDERS` is the one list: `MarketplaceConnection.provider` is a key of it.
Each entry names the client that talks to the marketplace, the settings it
needs in `.env`, the choices a listing needs before it is sent, and the
limits an item is held to before it is offered. A new marketplace is a new
client and a new entry.
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from ..config import Settings
from ..models.marketplaces import MarketplaceConnection
from . import ebay, etsy
from .base import MarketplaceError
from .ebay import EbayClient
from .etsy import EtsyClient

__all__ = ["PROVIDERS", "AnyClient", "Choice", "Provider", "client_for", "provider_of"]

#: A client of any marketplace, with its sign-in.
AnyClient = EtsyClient | EbayClient


@dataclass(frozen=True)
class Choice:
    """One choice a listing needs, kept in `MarketplaceConnection.settings`."""

    key: str
    #: As the Marketplaces page labels it.
    label: str
    #: As a sentence names it.
    phrase: str


@dataclass(frozen=True)
class Provider:
    """One marketplace ccweb can connect to."""

    code: str
    name: str
    client: type[EtsyClient] | type[EbayClient]
    choices: tuple[Choice, ...]
    #: The longest listing title it takes.
    title_max: int
    #: Whether it takes no item without a year.
    needs_year: bool
    #: Its settings in `.env`, all needed to sign in.
    keys: tuple[str, ...]

    def missing_keys(self, config: Settings) -> list[str]:
        """The settings `.env` lacks, the key that seals tokens among them."""
        return [
            name
            for name in (*self.keys, "MARKET_TOKEN_KEY")
            if not getattr(config, name.lower())
        ]


PROVIDERS: dict[str, Provider] = {
    "etsy": Provider(
        code="etsy",
        name="Etsy",
        client=EtsyClient,
        choices=(
            Choice("shipping_profile_id", "Shipping profile", "a shipping profile"),
            Choice("return_policy_id", "Return policy", "a return policy"),
            Choice("readiness_state_id", "Processing profile", "a processing profile"),
        ),
        title_max=etsy.TITLE_MAX,
        needs_year=True,
        keys=("ETSY_API_KEY", "ETSY_SHARED_SECRET"),
    ),
    "ebay": Provider(
        code="ebay",
        name="eBay",
        client=EbayClient,
        choices=(
            Choice("fulfillment_policy_id", "Shipping policy", "a shipping policy"),
            Choice("return_policy_id", "Return policy", "a return policy"),
            Choice("payment_policy_id", "Payment policy", "a payment policy"),
            Choice("postal_code", "Ships from ZIP code", "the ZIP code it ships from"),
        ),
        title_max=ebay.TITLE_MAX,
        needs_year=False,
        keys=("EBAY_CLIENT_ID", "EBAY_CLIENT_SECRET", "EBAY_RUNAME"),
    ),
}


def provider_of(connection: MarketplaceConnection) -> Provider:
    """The connection's marketplace; `MarketplaceError` for one not built."""
    provider = PROVIDERS.get(connection.provider)
    if provider is None:
        raise MarketplaceError(
            f"ccweb cannot send listings to {connection.provider} yet"
        )
    return provider


def client_for(
    connection: MarketplaceConnection, transport: httpx.BaseTransport | None
) -> AnyClient:
    """The client for the connection, over `transport` (None: the network)."""
    return provider_of(connection).client(connection, transport=transport)
