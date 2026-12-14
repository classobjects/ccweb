# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""PayPal REST client: requests, token cache, errors, webhook verification."""

import json
from collections.abc import Callable
from decimal import Decimal
from urllib.parse import parse_qs

import httpx
import pytest
from app import paypal
from app.config import settings
from app.mail import shop_link
from app.order_totals import Totals
from app.paypal import PayPalClient, PayPalError, VaultRequest

SECRET = "s3cr3t-value-xyz"


def _make(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    webhook_id: str | None = "WH-1",
) -> tuple[PayPalClient, list[httpx.Request]]:
    """Build a client over a mock transport; return it with the request log."""
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/v1/oauth2/token":
            n = sum(1 for r in seen if r.url.path == "/v1/oauth2/token")
            return httpx.Response(
                200, json={"access_token": f"tok-{n}", "expires_in": 3600}
            )
        return handler(request)

    cfg = settings.model_copy(
        update={
            "paypal_env": "sandbox",
            "paypal_client_id": "cid",
            "paypal_client_secret": SECRET,
            "paypal_webhook_id": webhook_id,
        }
    )
    http = httpx.Client(transport=httpx.MockTransport(record))
    return PayPalClient(cfg, http), seen


def _ok(request: httpx.Request) -> httpx.Response:
    """Answer any call with a bare success."""
    return httpx.Response(200, json={"id": "X"})


def _calls(seen: list[httpx.Request]) -> list[httpx.Request]:
    """The requests that are not token fetches."""
    return [r for r in seen if r.url.path != "/v1/oauth2/token"]


def test_token_is_fetched_once_and_reused() -> None:
    """Two calls share one token fetch, sent as basic auth."""
    c, seen = _make(_ok)
    c.get_order("A")
    c.get_order("B")
    tokens = [r for r in seen if r.url.path == "/v1/oauth2/token"]
    assert len(tokens) == 1
    assert tokens[0].headers["authorization"].startswith("Basic ")
    assert b"grant_type=client_credentials" in tokens[0].content
    assert _calls(seen)[0].headers["authorization"] == "Bearer tok-1"
    assert str(tokens[0].url).startswith("https://api-m.sandbox.paypal.com/")


def test_a_401_refreshes_the_token_once() -> None:
    """A 401 fetches a new token and retries; a second 401 is an error."""
    state = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        state["n"] += 1
        if state["n"] == 1:
            return httpx.Response(401, json={"name": "AUTHENTICATION_FAILURE"})
        return httpx.Response(200, json={"id": "A"})

    c, seen = _make(handler)
    assert c.get_order("A") == {"id": "A"}
    tokens = [r for r in seen if r.url.path == "/v1/oauth2/token"]
    assert len(tokens) == 2
    assert _calls(seen)[1].headers["authorization"] == "Bearer tok-2"

    c2, _ = _make(lambda r: httpx.Response(401, json={"name": "X"}))
    with pytest.raises(PayPalError) as err:
        c2.get_order("A")
    assert err.value.status == 401


def test_create_order_sends_the_breakdown() -> None:
    """Amounts are two-decimal strings; the request id header is set."""
    c, seen = _make(_ok)
    totals = Totals(
        subtotal=Decimal("100"),
        shipping=Decimal("5"),
        tax=Decimal("6.67"),
        total=Decimal("111.67"),
    )
    c.create_order(request_id="rid-1", total=totals, reference="ORD-9", vault=None)
    req = _calls(seen)[0]
    assert req.method == "POST"
    assert req.url.path == "/v2/checkout/orders"
    assert req.headers["paypal-request-id"] == "rid-1"
    body = json.loads(req.content)
    assert body["intent"] == "CAPTURE"
    unit = body["purchase_units"][0]
    assert unit["reference_id"] == "ORD-9"
    amount = unit["amount"]
    assert amount["currency_code"] == "USD"
    assert amount["value"] == "111.67"
    bd = amount["breakdown"]
    assert bd["item_total"] == {"currency_code": "USD", "value": "100.00"}
    assert bd["shipping"] == {"currency_code": "USD", "value": "5.00"}
    assert bd["tax_total"] == {"currency_code": "USD", "value": "6.67"}
    assert "payment_source" not in body


def test_save_during_purchase_asks_to_vault_on_success() -> None:
    """A vault request adds store_in_vault and the known customer id."""
    c, seen = _make(_ok)
    totals = Totals(
        subtotal=Decimal("10"),
        shipping=Decimal("0"),
        tax=Decimal("0"),
        total=Decimal("10"),
    )
    c.create_order(
        request_id="r",
        total=totals,
        reference="R",
        vault=VaultRequest(kind="card", paypal_customer_id="CUST1"),
    )
    body = json.loads(_calls(seen)[0].content)
    card = body["payment_source"]["card"]
    assert card["attributes"]["vault"]["store_in_vault"] == "ON_SUCCESS"
    assert card["attributes"]["customer"]["id"] == "CUST1"

    c.create_order(
        request_id="r2",
        total=totals,
        reference="R",
        vault=VaultRequest(kind="venmo", paypal_customer_id=None),
    )
    venmo = json.loads(_calls(seen)[1].content)["payment_source"]["venmo"]
    assert venmo["attributes"]["vault"]["store_in_vault"] == "ON_SUCCESS"
    assert "customer" not in venmo["attributes"]


def test_charge_saved_method_body() -> None:
    """A saved method is charged by its vault id; a card says it is stored.

    The card carries `stored_credential` (a merchant-initiated charge of a
    stored card); a PayPal wallet does not. The breakdown is checkout's.
    """
    c, seen = _make(_ok)
    totals = Totals(
        subtotal=Decimal("70"),
        shipping=Decimal("5"),
        tax=Decimal("0"),
        total=Decimal("75"),
    )
    c.charge_saved_method(
        request_id="offer-charge-3-0",
        total=totals,
        reference="ccweb-9",
        kind="card",
        vault_id="TOK-CARD",
    )
    c.charge_saved_method(
        request_id="offer-charge-4-1",
        total=totals,
        reference="ccweb-10",
        kind="paypal",
        vault_id="TOK-PP",
    )
    card_req, paypal_req = _calls(seen)
    assert card_req.method == "POST"
    assert card_req.url.path == "/v2/checkout/orders"
    assert card_req.headers["paypal-request-id"] == "offer-charge-3-0"
    body = json.loads(card_req.content)
    assert body["intent"] == "CAPTURE"
    unit = body["purchase_units"][0]
    assert unit["reference_id"] == "ccweb-9"
    assert unit["amount"] == {
        "currency_code": "USD",
        "value": "75.00",
        "breakdown": {
            "item_total": {"currency_code": "USD", "value": "70.00"},
            "shipping": {"currency_code": "USD", "value": "5.00"},
            "tax_total": {"currency_code": "USD", "value": "0.00"},
        },
    }
    assert body["payment_source"] == {
        "card": {
            "vault_id": "TOK-CARD",
            "stored_credential": {
                "payment_initiator": "MERCHANT",
                "payment_type": "UNSCHEDULED",
                "usage": "SUBSEQUENT",
            },
        }
    }
    assert paypal_req.headers["paypal-request-id"] == "offer-charge-4-1"
    assert json.loads(paypal_req.content)["payment_source"] == {
        "paypal": {"vault_id": "TOK-PP"}
    }


def test_error_carries_the_issue() -> None:
    """A 422 body gives status, first issue and debug id."""
    body = {
        "name": "UNPROCESSABLE_ENTITY",
        "message": "declined",
        "debug_id": "dbg-1",
        "details": [{"issue": "INSTRUMENT_DECLINED"}, {"issue": "OTHER"}],
    }
    c, _ = _make(lambda r: httpx.Response(422, json=body))
    with pytest.raises(PayPalError) as err:
        c.capture_order("O1", request_id="r")
    assert err.value.status == 422
    assert err.value.issue == "INSTRUMENT_DECLINED"
    assert err.value.debug_id == "dbg-1"


def test_errors_never_contain_the_secret() -> None:
    """Neither the secret nor a token appears in an error's text."""
    c, _ = _make(lambda r: httpx.Response(500, text="boom"))
    with pytest.raises(PayPalError) as err:
        c.get_order("O1")
    text = f"{err.value!s} {err.value!r}"
    assert SECRET not in text
    assert "tok-1" not in text

    def bad_token(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "invalid_client"})

    cfg = settings.model_copy(
        update={"paypal_client_id": "cid", "paypal_client_secret": SECRET}
    )
    c2 = PayPalClient(cfg, httpx.Client(transport=httpx.MockTransport(bad_token)))
    with pytest.raises(PayPalError) as err2:
        c2.get_order("O1")
    assert SECRET not in f"{err2.value!s} {err2.value!r}"


def test_verify_sends_the_body_unchanged() -> None:
    """The webhook event is spliced in as the bytes received."""
    c, seen = _make(
        lambda r: httpx.Response(200, json={"verification_status": "SUCCESS"})
    )
    raw = b'{"z":1,"amount": 1.10,  "a":"\\u00e9"}'
    headers = {
        "paypal-auth-algo": "SHA256withRSA",
        "paypal-cert-url": "https://api.paypal.com/cert",
        "paypal-transmission-id": "tid",
        "paypal-transmission-sig": "sig",
        "paypal-transmission-time": "2026-01-01T00:00:00Z",
    }
    assert c.verify_webhook(headers, raw) is True
    req = _calls(seen)[0]
    assert req.url.path == "/v1/notifications/verify-webhook-signature"
    assert raw in req.content
    sent = json.loads(req.content)
    assert sent["webhook_id"] == "WH-1"
    assert sent["transmission_id"] == "tid"
    assert sent["transmission_sig"] == "sig"
    assert sent["auth_algo"] == "SHA256withRSA"
    assert sent["cert_url"] == "https://api.paypal.com/cert"
    assert sent["transmission_time"] == "2026-01-01T00:00:00Z"

    c2, _ = _make(
        lambda r: httpx.Response(200, json={"verification_status": "FAILURE"})
    )
    assert c2.verify_webhook(headers, raw) is False


def test_verify_is_false_without_a_webhook_id() -> None:
    """No webhook id configured: False, and no request is made."""
    c, seen = _make(_ok, webhook_id=None)
    assert c.verify_webhook({}, b"{}") is False
    assert seen == []


def test_refund_and_vault_calls() -> None:
    """Refund bodies, vault paths, and a 404 delete counts as done."""
    c, seen = _make(_ok)
    c.refund_capture("CAP", amount=None, request_id="r1")
    c.refund_capture("CAP", amount=Decimal("5"), request_id="r2")
    full, part = _calls(seen)
    assert full.url.path == "/v2/payments/captures/CAP/refund"
    assert full.content == b"{}"
    assert full.headers["Prefer"] == "return=representation"
    assert part.headers["PayPal-Request-Id"] == "r2"
    assert json.loads(part.content) == {
        "amount": {"currency_code": "USD", "value": "5.00"}
    }
    c.create_setup_token(kind="paypal", paypal_customer_id="C", request_id="r3")
    st = json.loads(_calls(seen)[2].content)
    assert _calls(seen)[2].url.path == "/v3/vault/setup-tokens"
    assert st["customer"]["id"] == "C"
    assert "paypal" in st["payment_source"]
    c.create_payment_token("ST", request_id="r4")
    pt = _calls(seen)[3]
    assert pt.url.path == "/v3/vault/payment-tokens"
    assert json.loads(pt.content) == {
        "payment_source": {"token": {"id": "ST", "type": "SETUP_TOKEN"}}
    }

    c404, _ = _make(lambda r: httpx.Response(404, json={"name": "RESOURCE_NOT_FOUND"}))
    c404.delete_payment_token("T")
    c500, _ = _make(lambda r: httpx.Response(500, text="x"))
    with pytest.raises(PayPalError):
        c500.delete_payment_token("T")


def test_display_hints() -> None:
    """One hint per source kind."""
    card = {"card": {"brand": "VISA", "last_digits": "1111"}}
    assert paypal.display_hint(card) == ("card", "Visa ending 1111")
    pp = {"paypal": {"email_address": "a@b.com"}}
    assert paypal.display_hint(pp) == ("paypal", "a@b.com")
    assert paypal.display_hint(
        {"venmo": {"user_name": "@bob", "email_address": "e"}}
    ) == (
        "venmo",
        "@bob",
    )
    assert paypal.display_hint({"venmo": {"email_address": "e@x.com"}}) == (
        "venmo",
        "e@x.com",
    )


def test_client_is_built_lazily_and_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    """The module-level accessor returns one shared instance."""
    monkeypatch.setattr(paypal, "_client", None)
    first = paypal.client()
    assert paypal.client() is first
    assert isinstance(first, PayPalClient)


def test_setup_token_body_for_paypal_and_card() -> None:
    """paypal/venmo carry usage type and both URLs; card is an empty object."""
    c, seen = _make(_ok)
    c.create_setup_token(kind="paypal", paypal_customer_id="C", request_id="r")
    c.create_setup_token(kind="card", paypal_customer_id=None, request_id="r")
    pp, card = (json.loads(r.content) for r in _calls(seen))
    src = pp["payment_source"]["paypal"]
    assert src["usage_type"] == "MERCHANT"
    url = shop_link("/account")
    assert src["experience_context"] == {"return_url": url, "cancel_url": url}
    assert pp["customer"] == {"id": "C"}
    assert card == {"payment_source": {"card": {}}}


def test_order_vault_body_for_paypal_and_card() -> None:
    """The vault attributes differ by kind; the customer id rides along."""
    c, seen = _make(_ok)
    totals = Totals(
        subtotal=Decimal("1"),
        shipping=Decimal("0"),
        tax=Decimal("0"),
        total=Decimal("1"),
    )
    for kind in ("paypal", "card"):
        c.create_order(
            request_id="r",
            total=totals,
            reference="R",
            vault=VaultRequest(kind=kind, paypal_customer_id="C"),
        )
    pp, card = (json.loads(r.content)["payment_source"] for r in _calls(seen))
    assert pp["paypal"]["attributes"] == {
        "vault": {
            "store_in_vault": "ON_SUCCESS",
            "usage_type": "MERCHANT",
            "customer_type": "CONSUMER",
        },
        "customer": {"id": "C"},
    }
    assert card["card"]["attributes"] == {
        "vault": {"store_in_vault": "ON_SUCCESS"},
        "customer": {"id": "C"},
    }


def test_id_token_request_form() -> None:
    """The id token is asked for with and without a customer, and not cached."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"id_token": "IDT", "access_token": "a"})

    cfg = settings.model_copy(
        update={"paypal_client_id": "cid", "paypal_client_secret": SECRET}
    )
    c = PayPalClient(cfg, httpx.Client(transport=httpx.MockTransport(handler)))
    assert c.id_token() == "IDT"
    assert c.id_token(paypal_customer_id="CUST") == "IDT"
    assert len(seen) == 2
    assert seen[0].url.path == "/v1/oauth2/token"
    first = parse_qs(seen[0].content.decode())
    assert first == {
        "grant_type": ["client_credentials"],
        "response_type": ["id_token"],
    }
    second = parse_qs(seen[1].content.decode())
    assert second["target_customer_id"] == ["CUST"]
    assert seen[1].headers["authorization"].startswith("Basic ")


def test_vault_from_reads_either_key_spelling() -> None:
    """``attributes`` and ``attribute`` both work; absent data gives Nones."""
    vault = {"id": "V1", "status": "VAULTED", "customer": {"id": "C1"}}
    assert paypal.vault_from({"attributes": {"vault": vault}}) == (
        "V1",
        "VAULTED",
        "C1",
    )
    assert paypal.vault_from({"attribute": {"vault": vault}}) == ("V1", "VAULTED", "C1")
    assert paypal.vault_from({"email_address": "a@b.c"}) == (None, None, None)


_VERIFY_HEADERS = {"paypal-transmission-id": "tid"}


@pytest.mark.parametrize(
    "raw",
    [
        b'{}, "webhook_id": "ATTACKER"',
        b'{"a":1} {"b":2}',
        b"[1, 2]",
        b'"text"',
        b"",
        b"\xff\xfe{}",
    ],
    ids=["injection", "two-objects", "array", "string", "empty", "bad-utf8"],
)
def test_verify_refuses_a_body_that_is_not_one_object(raw: bytes) -> None:
    """Injection, non-objects and invalid UTF-8 are False with no request."""
    c, seen = _make(_ok)
    assert c.verify_webhook(_VERIFY_HEADERS, raw) is False
    assert seen == []


def test_verify_accepts_surrounding_whitespace() -> None:
    """Whitespace around the one object is harmless."""
    c, seen = _make(
        lambda r: httpx.Response(200, json={"verification_status": "SUCCESS"})
    )
    assert c.verify_webhook({}, b' \n{"a": 1.10}\n') is True
    assert b'"webhook_event": {"a": 1.10}}' in _calls(seen)[0].content


@pytest.mark.parametrize("bad", ["../v1/x", "a/b", "a?b", "", "a" * 65, "a b", "a#b"])
def test_a_malformed_id_is_refused_without_a_request(bad: str) -> None:
    """Ids bound for a URL path are validated; the value stays out of the error."""
    c, seen = _make(_ok)
    calls = [
        lambda: c.get_order(bad),
        lambda: c.capture_order(bad, request_id="r"),
        lambda: c.delete_payment_token(bad),
        lambda: c.refund_capture(bad, amount=None, request_id="r"),
    ]
    for call in calls:
        with pytest.raises(PayPalError) as err:
            call()
        assert err.value.status == 0
        assert err.value.issue == "INVALID_ID"
        assert bad not in str(err.value) or bad == ""
    assert seen == []


def test_empty_posts_are_json() -> None:
    """Capture and a full refund send a JSON content type and body {}."""
    c, seen = _make(_ok)
    c.capture_order("ORD1", request_id="r1")
    c.refund_capture("CAP1", amount=None, request_id="r2")
    for req in _calls(seen):
        assert req.headers["content-type"] == "application/json"
        assert json.loads(req.content) == {}


def test_a_capture_retried_after_a_401_keeps_its_request_id() -> None:
    """The retry of a money-moving POST carries the same PayPal-Request-Id."""
    state = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        state["n"] += 1
        if state["n"] == 1:
            return httpx.Response(401, json={"name": "AUTHENTICATION_FAILURE"})
        return httpx.Response(200, json={"id": "ORD1"})

    c, seen = _make(handler)
    c.capture_order("ORD1", request_id="same-id")
    first, second = _calls(seen)
    assert first.headers["paypal-request-id"] == "same-id"
    assert second.headers["paypal-request-id"] == "same-id"
    assert first.headers["authorization"] != second.headers["authorization"]


@pytest.mark.parametrize(
    "raw",
    [
        b'{"a": "' + b"x" * (paypal.MAX_WEBHOOK_BODY + 1) + b'"}',
        b'{"a": ' + b"[" * 100000 + b"}",
        b'{"a": NaN}',
        b'{"a": -Infinity}',
        b'{"a": Infinity}',
        b'{"a": 1, "a": 2}',
        b'{"a": {"b": 1, "b": 2}}',
        b'{"a": [{"b": 1, "b": 2}]}',
    ],
    ids=[
        "oversize",
        "deeply-nested",
        "nan",
        "minus-infinity",
        "infinity",
        "duplicate-top-level",
        "duplicate-nested",
        "duplicate-in-array",
    ],
)
def test_verify_refuses_hostile_bodies(raw: bytes) -> None:
    """Oversize, runaway nesting, NaN/Infinity and repeated keys send nothing."""
    c, seen = _make(_ok)
    assert c.verify_webhook(_VERIFY_HEADERS, raw) is False
    assert seen == []
