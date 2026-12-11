# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Opt-in checks against PayPal's sandbox; never part of the gate.

Set PAYPAL_SANDBOX_TEST=1 with sandbox credentials in the normal settings.
"""

import os
import uuid
from decimal import Decimal

import pytest
from app import paypal
from app.order_totals import Totals
from app.paypal import PayPalError

pytestmark = pytest.mark.skipif(
    not os.environ.get("PAYPAL_SANDBOX_TEST"),
    reason="set PAYPAL_SANDBOX_TEST to run against the PayPal sandbox",
)


def test_order_round_trip_and_unapproved_capture_refused() -> None:
    """Create and read an order; capturing it unapproved is refused."""
    c = paypal.client()
    totals = Totals(
        subtotal=Decimal("10.00"),
        shipping=Decimal("1.00"),
        tax=Decimal("0.50"),
        total=Decimal("11.50"),
    )
    order = c.create_order(
        request_id=str(uuid.uuid4()), total=totals, reference="SANDBOX-1", vault=None
    )
    assert order["id"]
    assert c.get_order(order["id"])["id"] == order["id"]
    with pytest.raises(PayPalError) as err:
        c.capture_order(order["id"], request_id=str(uuid.uuid4()))
    assert err.value.issue == "ORDER_NOT_APPROVED"
