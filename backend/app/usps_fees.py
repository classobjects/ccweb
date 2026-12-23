# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""What USPS charges to cover a domestic parcel, by the value declared.

The figures are the Postal Service's own published prices: Notice 123,
*Domestic -- Extra Services and Fees*, the Insurance and Registered Mail
tables (https://pe.usps.com/text/dmm300/Notice123.htm). They are kept here
and never fetched, so a slow or changed page cannot block or misprice a sale.

When USPS changes its prices, add a `FeeSchedule` to `SCHEDULES` with its
effective date; it may be added ahead of that day, and applies from it.

Up to `INCLUDED` a parcel is covered at no extra charge. Above that it is
insured, and above the schedule's `registered_above` it goes by Registered
Mail, which from there costs less and covers more than insurance does.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_CEILING, Decimal

__all__ = [
    "INCLUDED",
    "MOST_COVERED",
    "SCHEDULES",
    "FeeSchedule",
    "coverage_fee",
    "insurance_fee",
    "registered_fee",
    "schedule_on",
]

#: The value a parcel is covered for with no fee.
INCLUDED = Decimal(100)
#: The most USPS pays for a lost parcel, by Registered Mail.
MOST_COVERED = Decimal(50000)


@dataclass(frozen=True)
class FeeSchedule:
    """USPS's prices from one effective date.

    Each table is `(value not over, fee)` pairs, ascending. Past its last
    row, a table adds a step's fee for each step or part of one.
    """

    effective: date
    insurance: Sequence[tuple[Decimal, Decimal]]
    insurance_step: Decimal
    insurance_step_fee: Decimal
    registered: Sequence[tuple[Decimal, Decimal]]
    registered_step: Decimal
    registered_step_fee: Decimal
    #: The value above which a parcel goes by Registered Mail.
    registered_above: Decimal


def _table(*rows: tuple[int, str]) -> tuple[tuple[Decimal, Decimal], ...]:
    """Rows of `(value not over, fee)` as decimals."""
    return tuple((Decimal(value), Decimal(fee)) for value, fee in rows)


#: Every schedule, oldest first.
SCHEDULES: tuple[FeeSchedule, ...] = (
    FeeSchedule(
        effective=date(2026, 10, 4),
        insurance=_table(
            (50, "2.80"),
            (100, "3.50"),
            (200, "4.50"),
            (300, "4.55"),
            (400, "6.05"),
            (500, "7.55"),
            (600, "9.05"),
        ),
        insurance_step=Decimal(100),
        insurance_step_fee=Decimal("1.50"),
        registered=_table(
            (100, "21.50"),
            (500, "25.00"),
            (1000, "28.10"),
            (2000, "31.20"),
            (3000, "34.30"),
            (4000, "37.40"),
            (5000, "40.50"),
        ),
        registered_step=Decimal(1000),
        registered_step_fee=Decimal("3.10"),
        registered_above=Decimal(2200),
    ),
)


def schedule_on(day: date) -> FeeSchedule:
    """The schedule in effect on `day`; the oldest, for a day before them all."""
    in_effect = [each for each in SCHEDULES if each.effective <= day]
    return in_effect[-1] if in_effect else SCHEDULES[0]


def _fee(
    value: Decimal,
    table: Sequence[tuple[Decimal, Decimal]],
    step: Decimal,
    step_fee: Decimal,
) -> Decimal:
    """The fee for `value`: its row's, or the last row's plus the steps past it."""
    for not_over, fee in table:
        if value <= not_over:
            return fee
    last, fee = table[-1]
    steps = ((value - last) / step).to_integral_value(rounding=ROUND_CEILING)
    return fee + steps * step_fee


def insurance_fee(value: Decimal, schedule: FeeSchedule) -> Decimal:
    """USPS's fee to insure a parcel for `value`."""
    return _fee(
        value, schedule.insurance, schedule.insurance_step, schedule.insurance_step_fee
    )


def registered_fee(value: Decimal, schedule: FeeSchedule) -> Decimal:
    """USPS's Registered Mail fee for a parcel worth `value`.

    A value over `MOST_COVERED` pays what that value does: USPS charges and
    covers no more for it.
    """
    return _fee(
        min(value, MOST_COVERED),
        schedule.registered,
        schedule.registered_step,
        schedule.registered_step_fee,
    )


def coverage_fee(value: Decimal, day: date) -> Decimal:
    """What covering a parcel worth `value` costs on `day`; zero when included."""
    if value <= INCLUDED:
        return Decimal("0.00")
    schedule = schedule_on(day)
    if value > schedule.registered_above:
        return registered_fee(value, schedule)
    return insurance_fee(value, schedule)
