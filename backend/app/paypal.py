# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""PayPal REST client: orders, vault tokens, saved-method charges, refunds, webhooks.

A thin synchronous wrapper over PayPal's REST API (Orders v2, Payment Method
Tokens v3, Payments v2, Notifications v1). The client credentials come from
``Settings``; the secret and access tokens never reach an exception message or
a log line. Amounts are strings with two decimals, never floats.
"""

import base64
import json
import re
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal, NoReturn

import httpx

from app.config import Settings, settings
from app.mail import shop_link
from app.order_totals import Totals

_BASE_URLS = {
    "sandbox": "https://api-m.sandbox.paypal.com",
    "live": "https://api-m.paypal.com",
}
_TIMEOUT = 10.0
_TOKEN_MARGIN = 60.0
_CURRENCY = "USD"
MAX_WEBHOOK_BODY = 256 * 1024

Kind = Literal["paypal", "venmo", "card"]

_WEBHOOK_HEADERS = (
    ("auth_algo", "paypal-auth-algo"),
    ("cert_url", "paypal-cert-url"),
    ("transmission_id", "paypal-transmission-id"),
    ("transmission_sig", "paypal-transmission-sig"),
    ("transmission_time", "paypal-transmission-time"),
)


class PayPalError(Exception):
    """A failed PayPal call: HTTP status, first issue code and debug id."""

    def __init__(
        self,
        message: str,
        *,
        status: int,
        issue: str | None = None,
        debug_id: str | None = None,
    ) -> None:
        """Keep the status, the first ``details[].issue`` and PayPal's debug id."""
        super().__init__(message)
        self.status = status
        self.issue = issue
        self.debug_id = debug_id


@dataclass(frozen=True)
class VaultRequest:
    """Ask PayPal to save the payment method when the purchase succeeds."""

    kind: Kind
    paypal_customer_id: str | None = None


_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,64}")


def _safe_id(value: str) -> str:
    """An id fit for a URL path; anything else is refused before any request."""
    if not _ID_PATTERN.fullmatch(value):
        raise PayPalError("PayPal id is malformed", status=0, issue="INVALID_ID")
    return value


def _refuse_constant(name: str) -> NoReturn:
    """Refuse NaN and Infinity, which are not JSON."""
    raise ValueError(f"constant {name} is not JSON")


def _refuse_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Build an object, refusing a repeated key (parsers disagree on which wins)."""
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def _single_json_object(raw_body: bytes) -> str | None:
    """The body as text if it is exactly one plain JSON object, else None.

    Splicing anything else into the verify request could add sibling keys.
    The body is unauthenticated, so it is also bounded in size and depth, and
    refused when it has NaN/Infinity or a repeated key at any depth.
    """
    if len(raw_body) > MAX_WEBHOOK_BODY:
        return None
    decoder = json.JSONDecoder(
        parse_constant=_refuse_constant, object_pairs_hook=_refuse_duplicates
    )
    try:
        text = raw_body.decode("utf-8").strip()
        value, end = decoder.raw_decode(text)
    except (ValueError, RecursionError):  # includes UnicodeDecodeError
        return None
    if not isinstance(value, dict) or text[end:].strip():
        return None
    return text


def _money(value: Decimal) -> dict[str, str]:
    """An ``amount`` object: USD and a two-decimal string."""
    return {"currency_code": _CURRENCY, "value": f"{value:.2f}"}


def _error_from(response: httpx.Response) -> PayPalError:
    """Build a PayPalError from a failed response, with no credentials in it."""
    issue: str | None = None
    debug_id: str | None = None
    name = ""
    message = ""
    try:
        data = response.json()
    except ValueError:
        data = None
    if isinstance(data, dict):
        debug_id = data.get("debug_id")
        name = str(data.get("name") or data.get("error") or "")
        message = str(data.get("message") or data.get("error_description") or "")
        details = data.get("details")
        if isinstance(details, list) and details and isinstance(details[0], dict):
            issue = details[0].get("issue")
    text = f"PayPal {response.request.method} {response.request.url.path} failed: "
    text += f"HTTP {response.status_code}"
    for part in (name, issue, message):
        if part:
            text += f" {part}"
    return PayPalError(
        text, status=response.status_code, issue=issue, debug_id=debug_id
    )


def _vault_attributes(vault: VaultRequest) -> dict[str, Any]:
    """The ``attributes`` object of an order's payment source."""
    attributes: dict[str, Any] = {"vault": {"store_in_vault": "ON_SUCCESS"}}
    if vault.kind != "card":
        attributes["vault"]["usage_type"] = "MERCHANT"
        attributes["vault"]["customer_type"] = "CONSUMER"
    if vault.paypal_customer_id:
        attributes["customer"] = {"id": vault.paypal_customer_id}
    return attributes


def _capture_order_body(total: Totals, reference: str) -> dict[str, Any]:
    """A CAPTURE order for one purchase unit: the total and its breakdown."""
    amount = {
        **_money(total.total),
        "breakdown": {
            "item_total": _money(total.subtotal),
            "shipping": _money(total.shipping),
            "tax_total": _money(total.tax),
        },
    }
    return {
        "intent": "CAPTURE",
        "purchase_units": [{"reference_id": reference, "amount": amount}],
    }


class PayPalClient:
    """Calls PayPal with a cached OAuth token, refreshed once on a 401."""

    def __init__(self, config: Settings, http: httpx.Client | None = None) -> None:
        """Build from settings; tests pass an ``httpx.Client`` on a mock transport."""
        self._config = config
        self._base = _BASE_URLS[config.paypal_env]
        self._http = http or httpx.Client(timeout=_TIMEOUT)
        self._token: str | None = None
        self._expires_at = 0.0
        self._lock = threading.Lock()

    def _send(self, request: httpx.Request) -> httpx.Response:
        """Send one request, mapping transport failures to PayPalError."""
        try:
            return self._http.send(request)
        except httpx.HTTPError as exc:
            raise PayPalError(
                f"PayPal {request.method} {request.url.path} unreachable: "
                f"{type(exc).__name__}",
                status=0,
            ) from None

    def _fetch_token(self) -> str:
        """Get a new access token with the client credentials."""
        cid = self._config.paypal_client_id or ""
        secret = self._config.paypal_client_secret or ""
        basic = base64.b64encode(f"{cid}:{secret}".encode()).decode()
        request = self._http.build_request(
            "POST",
            f"{self._base}/v1/oauth2/token",
            headers={"Authorization": f"Basic {basic}"},
            data={"grant_type": "client_credentials"},
            timeout=_TIMEOUT,
        )
        response = self._send(request)
        if response.status_code >= 400:
            raise _error_from(response)
        data = response.json()
        self._token = str(data["access_token"])
        self._expires_at = time.monotonic() + float(data.get("expires_in", 0))
        return self._token

    def _bearer(self, *, refresh: bool = False) -> str:
        """The cached token, fetched when absent, stale or forced."""
        with self._lock:
            fresh = time.monotonic() < self._expires_at - _TOKEN_MARGIN
            if refresh or self._token is None or not fresh:
                return self._fetch_token()
            return self._token

    def _request(
        self,
        method: str,
        path: str,
        *,
        body: dict[str, Any] | None = None,
        raw: str | None = None,
        request_id: str | None = None,
        prefer: str | None = None,
        ok: tuple[int, ...] = (),
    ) -> dict[str, Any]:
        """Call PayPal; one token refresh on a 401; errors raise PayPalError."""
        for attempt in (0, 1):
            headers = {"Authorization": f"Bearer {self._bearer(refresh=attempt == 1)}"}
            if request_id:
                headers["PayPal-Request-Id"] = request_id
            if prefer:
                headers["Prefer"] = prefer
            content: bytes | None = None
            if raw is not None:
                content = raw.encode("utf-8")
            elif method == "POST":
                # An empty POST (capture, full refund) still needs a JSON body:
                # without a Content-Type PayPal answers 415.
                content = json.dumps({} if body is None else body).encode("utf-8")
            if content is not None:
                headers["Content-Type"] = "application/json"
            request = self._http.build_request(
                method,
                f"{self._base}{path}",
                headers=headers,
                content=content,
                timeout=_TIMEOUT,
            )
            response = self._send(request)
            if response.status_code == 401 and attempt == 0:
                continue
            break
        if response.status_code in ok:
            return {}
        if response.status_code >= 400:
            raise _error_from(response)
        if not response.content:
            return {}
        result: dict[str, Any] = response.json()
        return result

    def create_order(
        self,
        *,
        request_id: str,
        total: Totals,
        reference: str,
        vault: VaultRequest | None,
    ) -> dict[str, Any]:
        """Create a CAPTURE order with an item, shipping and tax breakdown."""
        body = _capture_order_body(total, reference)
        if vault is not None:
            body["payment_source"] = {
                vault.kind: {"attributes": _vault_attributes(vault)}
            }
        return self._request(
            "POST", "/v2/checkout/orders", body=body, request_id=request_id
        )

    def charge_saved_method(
        self,
        *,
        request_id: str,
        total: Totals,
        reference: str,
        kind: str,
        vault_id: str,
    ) -> dict[str, Any]:
        """Charge a saved method by its vault id, with no buyer present.

        One CAPTURE order with the same breakdown as `create_order`, paid
        from `payment_source.<kind>.vault_id`: PayPal captures it in the
        same call, so the answer is the order, `COMPLETED` with a capture
        when charged. A card also says it is a stored card the merchant
        charges (`stored_credential`); a PayPal wallet needs no such word.
        The request id makes a retry replay the first answer rather than
        charge twice.
        """
        source: dict[str, Any] = {"vault_id": vault_id}
        if kind == "card":
            source["stored_credential"] = {
                "payment_initiator": "MERCHANT",
                "payment_type": "UNSCHEDULED",
                "usage": "SUBSEQUENT",
            }
        body = _capture_order_body(total, reference)
        body["payment_source"] = {kind: source}
        return self._request(
            "POST", "/v2/checkout/orders", body=body, request_id=request_id
        )

    def id_token(self, *, paypal_customer_id: str | None = None) -> str:
        """A user id token for the JS SDK's vault flows; never cached or logged."""
        cid = self._config.paypal_client_id or ""
        secret = self._config.paypal_client_secret or ""
        basic = base64.b64encode(f"{cid}:{secret}".encode()).decode()
        form = {"grant_type": "client_credentials", "response_type": "id_token"}
        if paypal_customer_id:
            form["target_customer_id"] = paypal_customer_id
        request = self._http.build_request(
            "POST",
            f"{self._base}/v1/oauth2/token",
            headers={"Authorization": f"Basic {basic}"},
            data=form,
            timeout=_TIMEOUT,
        )
        response = self._send(request)
        if response.status_code >= 400:
            raise _error_from(response)
        return str(response.json()["id_token"])

    def get_order(self, order_id: str) -> dict[str, Any]:
        """Read an order."""
        return self._request("GET", f"/v2/checkout/orders/{_safe_id(order_id)}")

    def capture_order(self, order_id: str, *, request_id: str) -> dict[str, Any]:
        """Capture an approved order."""
        return self._request(
            "POST",
            f"/v2/checkout/orders/{_safe_id(order_id)}/capture",
            request_id=request_id,
        )

    def create_setup_token(
        self, *, kind: Kind, paypal_customer_id: str | None, request_id: str
    ) -> dict[str, Any]:
        """Start saving a payment method without a purchase."""
        source: dict[str, Any] = {}
        if kind != "card":
            return_url = shop_link("/account")
            source["usage_type"] = "MERCHANT"
            source["experience_context"] = {
                "return_url": return_url,
                "cancel_url": return_url,
            }
        body: dict[str, Any] = {"payment_source": {kind: source}}
        if paypal_customer_id:
            body["customer"] = {"id": paypal_customer_id}
        return self._request(
            "POST", "/v3/vault/setup-tokens", body=body, request_id=request_id
        )

    def create_payment_token(
        self, setup_token_id: str, *, request_id: str
    ) -> dict[str, Any]:
        """Turn an approved setup token into a saved payment token."""
        body = {
            "payment_source": {"token": {"id": setup_token_id, "type": "SETUP_TOKEN"}}
        }
        return self._request(
            "POST", "/v3/vault/payment-tokens", body=body, request_id=request_id
        )

    def delete_payment_token(self, token_id: str) -> None:
        """Delete a saved payment token; one already gone (404) counts as done."""
        self._request(
            "DELETE", f"/v3/vault/payment-tokens/{_safe_id(token_id)}", ok=(404,)
        )

    def refund_capture(
        self,
        capture_id: str,
        *,
        amount: Decimal | None,
        request_id: str,
        custom_id: str | None = None,
    ) -> dict[str, Any]:
        """Refund a capture; no amount means the full amount.

        `custom_id` comes back on the refund in PayPal's webhook, which is how
        a refund this shop made is told from one made on PayPal's own site.
        The whole refund is asked back (`Prefer: return=representation`), so
        its `amount` is PayPal's own: a retried request id answers with the
        refund it first made, whatever amount the retry asked for.
        """
        body: dict[str, Any] | None = None
        if amount is not None:
            body = {"amount": _money(amount)}
        if custom_id is not None:
            body = {**(body or {}), "custom_id": custom_id}
        return self._request(
            "POST",
            f"/v2/payments/captures/{_safe_id(capture_id)}/refund",
            body=body,
            request_id=request_id,
            prefer="return=representation",
        )

    def verify_webhook(self, headers: Mapping[str, str], raw_body: bytes) -> bool:
        """Ask PayPal whether a webhook delivery is genuine.

        The event is spliced in exactly as received: parsing and re-serializing
        it can change it and fail the signature check.
        """
        webhook_id = self._config.paypal_webhook_id
        if not webhook_id:
            return False
        lowered = {k.lower(): v for k, v in headers.items()}
        fields = {name: lowered.get(header, "") for name, header in _WEBHOOK_HEADERS}
        fields["webhook_id"] = webhook_id
        head = json.dumps(fields)[:-1]
        event = _single_json_object(raw_body)
        if event is None:
            return False
        raw = f'{head}, "webhook_event": {event}}}'
        result = self._request(
            "POST", "/v1/notifications/verify-webhook-signature", raw=raw
        )
        return result.get("verification_status") == "SUCCESS"


_client: PayPalClient | None = None


def client() -> PayPalClient:
    """The shared client, built on first use from the settings."""
    global _client
    if _client is None:
        _client = PayPalClient(settings)
    return _client


def vault_from(
    payment_source_kind: Mapping[str, Any],
) -> tuple[str | None, str | None, str | None]:
    """(vault id, vault status, customer id) from a capture's ``payment_source.<kind>``.

    PayPal's documents show the key as both ``attributes`` and ``attribute``.
    """
    attributes = (
        payment_source_kind.get("attributes")
        or payment_source_kind.get("attribute")
        or {}
    )
    vault = attributes.get("vault") or {}
    customer = vault.get("customer") or attributes.get("customer") or {}
    return vault.get("id"), vault.get("status"), customer.get("id")


def display_hint(payment_source: Mapping[str, Any]) -> tuple[str, str]:
    """The kind of a saved payment source and a short label for it."""
    if "card" in payment_source:
        card = payment_source["card"]
        brand = str(card.get("brand", "")).replace("_", " ").title()
        return "card", f"{brand} ending {card.get('last_digits', '')}"
    if "venmo" in payment_source:
        venmo = payment_source["venmo"]
        return "venmo", str(venmo.get("user_name") or venmo.get("email_address", ""))
    paypal = payment_source.get("paypal", {})
    return "paypal", str(paypal.get("email_address", ""))
