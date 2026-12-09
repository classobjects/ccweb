@echo off
rem (c) Copyright 2026 Nathaniel Mills
rem Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
rem SPDX-License-Identifier: Apache-2.0
rem ---------------------------------------------------------------------------
rem  ccweb_pmg.cmd - gather a PMG grading submission's results into a workbook.
rem
rem    .\scripts\ccweb_pmg.cmd urls INVOICE           the pages to open
rem    .\scripts\ccweb_pmg.cmd console EXPORT         the browser console script
rem    .\scripts\ccweb_pmg.cmd worksheet EXPORT       the worksheet to fill in
rem    .\scripts\ccweb_pmg.cmd sellers EXPORT         the order-page seller scripts
rem    .\scripts\ccweb_pmg.cmd build EXPORT [opts]    the results workbook
rem
rem  EXPORT is PMG's InvoiceDetailReport-INVOICE.csv; the other files are
rem  found beside it. Runs python -m pmg_submission from where you stand, so
rem  a relative EXPORT means the folder you are in. Needs no database: the
rem  purchase costs come from the newest backup workbook in CCWEB_BACKUP_DIR.
rem  The steps, and which happen in your browser: docs\pmg-submission-results.md.
rem ---------------------------------------------------------------------------
setlocal EnableExtensions

call "%~dp0ccweb_env.cmd" || exit /b 2
set "PYTHONPATH=%~dp0..\backend"
"%ENVDIR%\python.exe" -m pmg_submission %*
exit /b %errorlevel%
