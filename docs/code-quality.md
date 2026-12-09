# Code quality

**What this covers.** The quality gates every change must pass:

- Python formatting, linting, types and tests;
- frontend linting, formatting, tests and bundle isolation;
- a guard against leftover mutation-test scaffolding.

For each it gives the configuration behind it, and it lists the few
deliberate exceptions.

**Who it is for.** Anyone about to commit, and anyone tempted to silence a
finding rather than fix it.

**Why it matters.** Every gate is at zero findings. So any finding is new and
real -- there is no backlog to read past. That stays true only on two
conditions: nothing is ignored to spare the codebase work, and the gate's
exit code decides, not a skim of its output.

One command runs everything. Check only, Windows (cmd):

```console
cd /d %USERPROFILE%\dev\ccweb
.\scripts\ccweb_check.cmd
```

Linux (bash):

```console
cd ~/dev/ccweb
./scripts/ccweb_check.sh
```

With `fix`, it first runs ruff format, ruff check --fix and prettier --write,
then checks. Windows (cmd):

```console
cd /d %USERPROFILE%\dev\ccweb
.\scripts\ccweb_check.cmd fix
```

Linux (bash):

```console
cd ~/dev/ccweb
./scripts/ccweb_check.sh fix
```

Both run the same gates in the same order.

If anything fails, the gate exits non-zero and prints `FAILED:` with the
names of the failed stages. Gate on that exit code. Do not pipe the output
through a filter that replaces it.

From Git Bash, use the `cmd //c` form in
[environment-setup-windows.md](environment-setup-windows.md) (*Gotchas*): a
single `/c` runs nothing and exits 0. Never run two gates at once: both
pytest runs use the same test databases.

The gate reports its timing as it goes:

- The run begins by saying when the whole gate should finish.
- Each stage prints when it started and, from the last complete run, about
  when it should end.
- The run ends with every stage's time and the total.

The times are kept in `gate-times.json` in the logs folder (`CCWEB_LOG_DIR`).
Only a run that reaches the end replaces them (`backend/app/gate_clock.py`).

The Python tests run in parallel (`pytest-xdist`), one worker per core up to
eight. Each worker builds and drops its own database -- `ccwebdb_gw0_test`,
`ccwebdb_gw1_test` and so on -- so no two workers share one. Eight workers
stay well inside PostgreSQL's default 100 connections, and more saved little
when measured. Only the gate runs the tests in parallel. `pytest` run by
hand, on one file or all, is one process on `ccwebdb_test`. No test touches
`ccwebdb`.

How the suites are built:

- **Backend** (`backend/tests/`, pytest). Each test runs inside a
  transaction that is rolled back, and the suite-wide invariants in
  `conftest.py` are checked after every test. Race tests use real threads,
  because a test that serializes its requests passes with the lock
  removed.
- **Frontend** (`vitest`, beside the source). Tests render components and
  read the real request bodies they send.

---

## What runs

In order:

| Stage | Tool | Configured in |
|---|---|---|
| Python formatting | `ruff format --check` | `pyproject.toml` `[tool.ruff]`, `[tool.ruff.format]` |
| Python linting | `ruff check` | `pyproject.toml` `[tool.ruff.lint]` |
| Mutation-scaffolding guard | `findstr /S /N` (Windows) or `grep -rn` (Linux) over `backend/app/*.py` | `scripts/ccweb_check.cmd`, `scripts/ccweb_check.sh` |
| Python types | `mypy` | `pyproject.toml` `[tool.mypy]` |
| Python tests | `pytest -n auto --maxprocesses 8` (from `backend`) | `pyproject.toml` `[tool.pytest.ini_options]`; workers in the gate scripts |
| Frontend linting | `eslint --max-warnings 0` | `frontend/eslint.config.js` |
| Frontend formatting | `prettier --check` | `frontend/.prettierrc.json`, `frontend/.prettierignore` |
| Frontend tests | `vitest run` | `frontend/vite.config.js` |
| Frontend bundle isolation | `vite build`, then `frontend/scripts/check-bundle-isolation.mjs` | `frontend/vite.config.js` (`bundleGraph()`) |

Python tools run from the `ccwebdb` conda environment, and Node tools from
`frontend\node_modules`; both are invoked by path. If
`frontend\node_modules\eslint` is missing, the frontend stages are reported as
**SKIPPED** and the run fails (`frontend-not-installed`). An unrun check is
not a passed one.

`eslint` fails on any warning as well as any error (`--max-warnings 0`, in the
gate and in `npm run lint` alike). A warning is never left to accumulate.

**One tool owns layout, another owns correctness.** `ruff format` decides line
breaks, and `ruff check` has no opinions about them. On the frontend,
`eslint-config-prettier` goes last in the eslint config and switches off every
stylistic rule. Both formatters use an 88-column line.

**Markdown is not reformatted.** `ruff format` excludes `docs/**/*.md`. Specs
quote code *fragments*, indented to show where they go; formatting them as
modules would dedent and reflow them into different code.

**Tests fail on warnings that signal bugs.** pytest runs with
`--strict-markers`. It turns these warnings into errors:

- every `DeprecationWarning`, bar one named anyio alias;
- SQLAlchemy's "cartesian product" warning. It almost always means two
  aliases of one table were mixed in a query, silently doubling every sum.

The two registered markers, `claim_invariant_waiver` and
`auction_invariant_waiver`, each need a `reason=`. They are the only
opt-outs from the suite-wide invariants in `backend/tests/conftest.py`.

---

## Every source file opens with the copyright header

Three lines, in the file's own comment syntax:

```python
# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
```

The comment syntax by language: `//` in JavaScript, `rem` in cmd, `--` in
SQL, one `/* ... */` block in CSS and one `<!-- ... -->` block in HTML.

The header is the file's first lines. The exception is a line that must come
first, which stays first: `#!`, `# shellcheck shell=`, `@echo off` (or every
`rem` line is echoed) and `<!doctype html>`. In Python the header sits above
the module docstring, which is still the docstring: a comment is not a
statement.

It is on:

- Python, JavaScript, CSS, HTML, shell, cmd and SQL files;
- the Alembic template, so a new migration starts with it;
- the TOML, INI, properties and systemd files;
- `deploy/Caddyfile` and `.env.example`.

It is not on JSON, which takes no comment, nor on documents and images, which
`LICENSE` and `NOTICE` cover. `test_repo_contracts.py` refuses a file in that
list without it.

## Nothing is ignored to spare the codebase work

The ruff rule set is broad:

- pycodestyle (`E`, `W`), pyflakes (`F`), import order (`I`);
- pyupgrade (`UP`), bugbear (`B`), simplification (`SIM`), comprehensions
  (`C4`), ruff's own (`RUF`);
- pathlib preference (`PTH`), return hygiene (`RET`);
- **`D`: every public class, method and function carries a docstring, Google
  convention**;
- **`ANN`: every function is annotated**.

Three rule exceptions exist (`pyproject.toml`), each because the rule does not
describe the code, plus Alembic's generated files:

**`D203` and `D213` are mutually exclusive with rules that are enabled.**
`D203` wants a blank line before a class docstring and `D211` none. `D213`
wants the summary on the second line and `D212` on the first. One of each
pair must be chosen.

**Tests are exempt from `D103` only.** A pytest function is invoked by the
framework and imported by nothing. "Undocumented *public* function" does not
describe it; its name is the summary. Everything else applies to tests as to
application code, and a test with a reason worth recording has a real
docstring.

**Routers are exempt from `B008`.** FastAPI declares parameters by calling
`File()`, `Form()` and `Depends()` in the default. B008 is right in general
and wrong for this framework.

**Alembic's generated files are not linted as project code.**
`backend/alembic/versions` is excluded from ruff and lies outside mypy's
`files`. A revision is written from Alembic's template, so checking it checks
the template. `backend/alembic/env.py`, also generated, is exempt from `D`,
`ANN` and `I`.

Inline suppressions are few and tracked:

- `backend/app` carries no inline `# noqa` or `# type: ignore`.
- The tests carry a few `# type: ignore[<code>]`, each scoped to one error
  code. mypy's `warn_unused_ignores` fails any that stops being needed.
- There are two `# noqa`, both an `F401` on an import of the models made for
  its side effect: one in `test_schema.py`, one in `backend/alembic/env.py`.

---

## Types

`mypy` fails the build like any other gate. It checks `backend/app`,
`backend/tests`, `backend/ui_guide` and `backend/pmg_submission` with the
`pydantic.mypy` plugin. It requires every function
to be fully annotated (`disallow_untyped_defs`, `disallow_incomplete_defs`).
It also sets `check_untyped_defs`, `strict_equality`, `no_implicit_optional`
and the warnings for redundant casts and unused ignores.

### Two traps

**`ReferenceMixin` is a plain mixin, so a checker cannot see the declarative
attributes.** It is always combined with `Base`, but `type[ReferenceMixin]`
does not say so. `__tablename__`, `__table__` and the keyword constructor
therefore read as missing.

A `TYPE_CHECKING` block in `models/base.py` mirrors `DeclarativeBase`'s own
declarations. Two rules hold for it:

- It must *match* those declarations, not improve on them. Annotating
  `__tablename__` as `ClassVar[str]` instead of `Any` -- the obvious
  improvement -- is an override conflict on every concrete classifier table.
- It must stay under `TYPE_CHECKING`. At runtime an `__init__` there would
  precede `Base` in the MRO and shadow the declarative constructor.

**`__mapper_args__` is a `@declared_attr.directive`, not a dict literal.**
`VersionedMixin` (`models/base.py`) sets it, to make `version` the
`version_id_col` of the six models that carry one: `inventory_item`,
`listing`, `sales_venue`, `sales_lot`, `sales_order`, `auction`.

As a literal it is caught in a pincer:

- `RUF012` wants `ClassVar` on a mutable class attribute;
- mypy rejects `ClassVar`, for the reason above;
- `Final` is "cannot override writable attribute with a final one".

A directive is not an attribute assignment, and it matches how
`__table_args__` is written.
`test_a_second_writer_is_refused_rather_than_silently_winning`
(`test_concurrent_writes.py`) proves it still fires. It expects a
`StaleDataError`, which cannot be raised unless `version_id_col` is
configured.

### Where a type is genuinely two things

`seeding.py` walks `SEEDABLE`: every classifier plus `Composition`.
`Composition` has `__tablename__` and `__table__` but not `ReferenceMixin`'s
`code` and `label`. Python has no intersection type, so `SeedableModel` is a
union. Where the seeder needs a column only one of them has, it reads
`__table__.columns`. That puts the runtime guard and its use in the same
place.

---

## Frontend bundle isolation

One source tree builds two applications:

- the shop: `src/store/`, entry `index.html`;
- the management console: `src/management/`, entry `management.html`.

Shared code lives in `src/shared/`. Neither application may ship the other's
code, and shared code may depend on neither. That is checked on two
channels, because each catches what the other cannot:

1. **The source, by `eslint`.**
   - `no-restricted-imports` catches a static
     `import ... from '../management/...'` in shop code, the reverse, and
     either from `src/shared/`.
   - `no-restricted-syntax` on `ImportExpression` catches a dynamic
     `import()` with a literal specifier, which `no-restricted-imports` does
     not inspect.
2. **The built artefact, by `check-bundle-isolation.mjs`.**
   - A Rollup plugin (`bundleGraph()` in `vite.config.js`) emits
     `dist/.vite/bundle-graph.json` from `generateBundle`. That is the one
     point where Rollup exposes each chunk's actual module membership.
   - The check walks every chunk reachable from each entry, following
     dynamic imports too. (A computed specifier such as
     ``import(`../management/pages/${name}.jsx`)`` is invisible to eslint.)
   - It fails if any chunk contains a module from the other application's
     tree. It is symmetric.

It does **not** use Vite's `manifest.json` or grep the built JavaScript:

- The manifest never lists a chunk's modules. So it cannot say whether the
  chunk shared by both entries holds a console module -- exactly the case to
  catch.
- Minification renames identifiers, so a text search can pass for the wrong
  reason.

The gate deletes `dist` before building, so a failed build cannot leave a
stale graph for the check to read.

---

## Mutation-scaffolding guard

The gate fails if any `.py` file under `backend\app` contains `if False:`,
`if True:` or the text `MUTATION` (case-sensitive), found with
`findstr /S /N` (`grep -rn` on Linux).

Mutation testing is how guarantees are tested here: disable a guard to
confirm its test goes red, then restore it. A mutation left behind is a
disabled guard in production.

The guard catches the two literal forms directly. Some mutations have no
`if` to negate -- for example, deleting an `AdminUser` dependency from an
endpoint. Those leave nothing to grep for. So **the convention is to leave a
`MUTATION` comment at the site while any such mutation is in place**, and
this stage then catches the marker.

A marker-less mutation of that shape, or an equivalent form such as `if 0:`,
is not detectable here. That is a known limit, not an oversight to close
with more `findstr` patterns.

---

## Fast Refresh

`react-refresh/only-export-components` fires when a module exports a
component *and* something that is not one. Vite then cannot hot-swap an edit
to that file. It falls back to a full reload, losing the app's state. The
rule is a warning, which `--max-warnings 0` makes fatal.

Each context is therefore split in two:

- a `-context.js` module holds the context and its hook;
- `.jsx` modules export only components, the provider among them. A constant
  beside them is allowed, by the rule's `allowConstantExport`.

The pairs:

| Context and hook | Components |
|---|---|
| `shared/auth-context.js` | `shared/auth.jsx` |
| `shared/reference-context.js` | `shared/reference.jsx` |
| `store/cart-context.js` | `store/cart.jsx` |
| `management/help-context.js` | `management/HelpBar.jsx` |

The `-context` modules import nothing but React, so there are no cycles.
For the same reason, constants and helpers that pages and their tests share
go in a plain `.js` module beside them (`management/pages/listing-labels.js`,
`store/pages/lot-entry.js`).

---

## Dependency overrides

`frontend/package.json` forces one transitive package. The file cannot say
why itself, so the reason is here:

| Override | Why |
|---|---|
| `minimatch` `^11.0.1` | Advisory GHSA-g3hv-75wg-m249 (denial of service from a crafted glob) affects 7.0.0 to 11.0.0. It reaches the tree only through eslint, whose newest release still asks for `^10`; npm's own fix is going back to eslint 9. With 11, eslint lints the same files under the same resolved config. Drop the override once eslint asks for 11 itself. |
