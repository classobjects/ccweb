# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""USPS's fees to cover a parcel, against its published October 2026 tables."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from app import usps_fees
from app.usps_fees import (
    MOST_COVERED,
    SCHEDULES,
    coverage_fee,
    insurance_fee,
    registered_fee,
    schedule_on,
)

DAY = date(2026, 12, 23)


@pytest.mark.parametrize(
    ("value", "fee"),
    [
        ("0.00", "0.00"),
        ("100.00", "0.00"),
        ("100.01", "4.50"),
        ("200.00", "4.50"),
        ("200.01", "4.55"),
        ("300.01", "6.05"),
        ("400.01", "7.55"),
        ("500.01", "9.05"),
        ("600.00", "9.05"),
        ("600.01", "10.55"),
        ("700.00", "10.55"),
        ("700.01", "12.05"),
        ("1000.00", "15.05"),
        ("2200.00", "33.05"),
        # From here by Registered Mail.
        ("2200.01", "34.30"),
        ("3000.00", "34.30"),
        ("3000.01", "37.40"),
        ("5000.00", "40.50"),
        ("5000.01", "43.60"),
        ("10000.00", "56.00"),
        ("50000.00", "180.00"),
        ("50000.01", "180.00"),
        ("90000.00", "180.00"),
    ],
)
def test_the_fee_for_a_value(value: str, fee: str) -> None:
    assert coverage_fee(Decimal(value), DAY) == Decimal(fee)


@pytest.mark.parametrize("schedule", SCHEDULES)
def test_registered_mail_begins_where_it_costs_less(
    schedule: usps_fees.FeeSchedule,
) -> None:
    """Up to `registered_above` insurance is no dearer; past it, Registered is."""
    cent = Decimal("0.01")
    at = schedule.registered_above
    for value in range(200, int(at) + 1, 100):
        assert insurance_fee(Decimal(value), schedule) <= registered_fee(
            Decimal(value), schedule
        )
    for value in range(int(at), 5000, 100):
        assert registered_fee(value + cent, schedule) < insurance_fee(
            value + cent, schedule
        )


def test_schedules_are_in_date_order() -> None:
    dates = [each.effective for each in SCHEDULES]
    assert dates == sorted(set(dates))


def test_a_schedule_applies_from_its_own_day(monkeypatch: pytest.MonkeyPatch) -> None:
    now = SCHEDULES[0]
    later = usps_fees.FeeSchedule(
        effective=date(2027, 1, 17),
        insurance=((Decimal(200), Decimal("9.99")),),
        insurance_step=now.insurance_step,
        insurance_step_fee=now.insurance_step_fee,
        registered=now.registered,
        registered_step=now.registered_step,
        registered_step_fee=now.registered_step_fee,
        registered_above=now.registered_above,
    )
    monkeypatch.setattr(usps_fees, "SCHEDULES", (now, later))
    assert coverage_fee(Decimal(150), date(2027, 1, 16)) == Decimal("4.50")
    assert coverage_fee(Decimal(150), date(2027, 1, 17)) == Decimal("9.99")
    # A day before every schedule is priced by the oldest.
    assert schedule_on(date(2020, 1, 1)) is now


def test_no_more_is_charged_than_usps_covers() -> None:
    schedule = SCHEDULES[0]
    assert registered_fee(MOST_COVERED * 2, schedule) == registered_fee(
        MOST_COVERED, schedule
    )
