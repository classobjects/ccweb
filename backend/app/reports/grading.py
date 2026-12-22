# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Collection: the pieces flagged for grading.

`cb_grading`: one row per live item whose grading flag is set -- `send`,
to go to a grading service, or `sent`, gone to one. Sorted by the flag,
alphabetically, so those still to send come first and those sent follow;
within each, by item code. A piece not being considered for grading has no
flag and is not listed. Each row opens the item's editor, where the flag is
changed or cleared.
"""

from __future__ import annotations

from sqlalchemy import FromClause, select
from sqlalchemy.orm import Session

from ..models import Grade, GradeDesignation, GradingService
from .base import Column, Report, ReportResult
from .live_params import NOTHING_MATCHES, LiveParams, item_drill, live_where
from .registry import register
from .tables import ITEM as _I
from .tables import KIND as _K

__all__ = ["CB_GRADING"]

_GR = Grade.__table__.alias("g")
_GD = GradeDesignation.__table__.alias("gd")
_GS = GradingService.__table__.alias("gs")

#: The flag as a reader sees it.
FLAG_LABELS: dict[str, str] = {"send": "Send", "sent": "Sent"}

_COLUMNS = [
    Column("item", "Item", "text"),
    Column("grading", "Grading", "text"),
    Column("description", "Description", "text"),
    Column("kind", "Kind", "text"),
    Column("grade", "Grade", "text"),
    Column("grading_service", "Grading service", "text"),
]


def _grade_text(grade: str | None, designation: str | None) -> str:
    """The grade and its designation as one phrase, or '' with neither."""
    return " ".join(part for part in (grade, designation) if part)


def _cb_grading(db: Session, params: LiveParams) -> ReportResult:
    """The flagged items: those to send, then those sent, each by item code."""
    src: FromClause = (
        _I.join(_K, _K.c.id == _I.c.item_kind_id)
        .outerjoin(_GR, _GR.c.id == _I.c.grade_id)
        .outerjoin(_GD, _GD.c.id == _I.c.grade_designation_id)
        .outerjoin(_GS, _GS.c.id == _I.c.grading_service_id)
    )
    src, where = live_where(src, params)
    found = (
        db.execute(
            select(
                _I.c.item_code,
                _I.c.grading_flag,
                _I.c.description,
                _K.c.code.label("kind_code"),
                _K.c.label.label("kind"),
                _GR.c.label.label("grade"),
                _GD.c.label.label("designation"),
                _GS.c.label.label("grading_service"),
            )
            .select_from(src)
            .where(*where, _I.c.grading_flag.is_not(None))
            .order_by(_I.c.grading_flag, _I.c.item_code)
        )
        .mappings()
        .all()
    )
    if not found:
        return ReportResult(
            columns=_COLUMNS, rows=[], drills=[], notes=[NOTHING_MATCHES]
        )

    rows: list[dict[str, object]] = []
    drills: list[str | None] = []
    counts = dict.fromkeys(FLAG_LABELS, 0)
    for row in found:
        counts[row["grading_flag"]] += 1
        rows.append(
            {
                "item": row["item_code"],
                "grading": FLAG_LABELS[row["grading_flag"]],
                "description": row["description"] or "",
                "kind": row["kind"],
                "grade": _grade_text(row["grade"], row["designation"]),
                "grading_service": row["grading_service"] or "",
            }
        )
        drills.append(item_drill(row["kind_code"], row["item_code"]))

    return ReportResult(
        columns=_COLUMNS,
        rows=rows,
        drills=drills,
        totals={
            "item": f"{len(rows)} items",
            "grading": f"{counts['send']} to send, {counts['sent']} sent",
            "description": None,
            "kind": None,
            "grade": None,
            "grading_service": None,
        },
        link_column="item",
    )


CB_GRADING = register(
    Report(
        id="cb_grading",
        group="Collection",
        title="Grading",
        purpose="The pieces flagged for grading: those to send first, then "
        "those sent, each by item code, with the grade and grading service "
        "they have now. A row opens the item, where the flag is changed.",
        params=LiveParams,
        run=_cb_grading,
    )
)
