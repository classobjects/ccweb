#!/usr/bin/env bash
# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
# ---------------------------------------------------------------------------
#  ccweb_pmg.sh - gather a PMG grading submission's results into a workbook.
#
#    ./scripts/ccweb_pmg.sh urls INVOICE           the pages to open
#    ./scripts/ccweb_pmg.sh console EXPORT         the browser console script
#    ./scripts/ccweb_pmg.sh worksheet EXPORT       the worksheet to fill in
#    ./scripts/ccweb_pmg.sh sellers EXPORT         the order-page seller scripts
#    ./scripts/ccweb_pmg.sh build EXPORT [opts]    the results workbook
#
#  The bash twin of ccweb_pmg.cmd. EXPORT is PMG's
#  InvoiceDetailReport-INVOICE.csv; the other files are found beside it.
#  Runs python -m pmg_submission from where you stand, so a relative EXPORT
#  means the folder you are in. Needs no database: the purchase costs come
#  from the newest backup workbook in CCWEB_BACKUP_DIR. The steps, and which
#  happen in your browser: docs/pmg-submission-results.md.
# ---------------------------------------------------------------------------
set -u
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
. "$here/ccweb_env.sh" || exit 2
PYTHONPATH="$here/../backend" "$ENVDIR/bin/python" -m pmg_submission "$@"
exit $?
