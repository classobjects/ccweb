# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Guard against the models and the Alembic migrations drifting apart.

The first revision is a baseline: `backend/alembic/baseline.sql`, the schema
as it stood when the history was squashed. These tests build a database by
running the migrations alone and hold it against the models, the views and
the SQL functions the application defines -- the test suite's own database
is built from those, so a difference would pass every other test.
"""

from __future__ import annotations

import importlib.util
import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.command import current, downgrade, upgrade
from alembic.config import Config
from alembic.migration import MigrationContext
from app.config import settings
from app.database import Base
from app.models.sales import FIRST_ORDER_NUMBER
from app.models.views import ALL_VIEWS
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from tests.conftest import TEST_URL, drop_database

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _upgrade(url: str) -> None:
    """Run every migration against `url`."""
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    config.set_main_option("sqlalchemy.url", url)
    upgrade(config, "head")


def test_a_configured_url_with_a_percent_sign_reaches_alembic_intact(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`env.py` falls back to the app's URL, which may hold a `%`.

    Alembic's config is a `ConfigParser`, which reads `%` as interpolation;
    a URL-encoded password (`p%40ss`) must arrive as written. `current` only
    reads `alembic_version`, on the suite's own database.
    """
    url = engine.url.update_query_dict({"application_name": "ccweb%test"})
    rendered = url.render_as_string(hide_password=False)
    assert "%" in rendered
    monkeypatch.setattr(settings, "database_url", rendered)
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    assert config.get_main_option("sqlalchemy.url", None) is None
    current(config)
    assert config.get_main_option("sqlalchemy.url") == rendered


def test_offline_mode_is_refused_with_the_reason() -> None:
    """`alembic upgrade --sql` stops with a message, not a half-written script.

    The baseline and the data migrations read the database as they run, so
    there is no SQL to emit without one. Offline mode connects to nothing,
    so this touches no database.
    """
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    config.set_main_option(
        "sqlalchemy.url", TEST_URL.render_as_string(hide_password=False)
    )
    with pytest.raises(RuntimeError, match="migrations run online only"):
        upgrade(config, "head", sql=True)


class _VersionOnly:
    """A stand-in bind that answers the version query and records the rest."""

    def __init__(self, version: str) -> None:
        """Answer `SHOW server_version_num` with `version`."""
        self.version = version
        self.executed: list[str] = []

    def exec_driver_sql(self, statement: str) -> _VersionOnly:
        """Record the statement; this object is its own result."""
        self.executed.append(statement)
        return self

    def scalar_one(self) -> str:
        """The version, as PostgreSQL reports it: text."""
        return self.version


@pytest.mark.parametrize(
    ("version", "refused"), [("160004", True), ("170000", False), ("180001", False)]
)
def test_the_baseline_refuses_a_server_older_than_17(
    monkeypatch: pytest.MonkeyPatch, version: str, refused: bool
) -> None:
    """Below PostgreSQL 17 the baseline stops before creating anything.

    The revision is loaded from its file and given a stand-in bind, so no
    database is involved: what is asserted is the order -- the version is
    asked first, and the frozen SQL is run only when the server is new enough.
    """
    path = BACKEND_DIR / "alembic" / "versions" / "3f9d1c7a2b64_baseline.py"
    spec = importlib.util.spec_from_file_location("baseline_revision", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    bind = _VersionOnly(version)
    monkeypatch.setattr(module.op, "get_bind", lambda: bind)

    if refused:
        with pytest.raises(RuntimeError, match="PostgreSQL 17 or later"):
            module.upgrade()
        assert bind.executed == ["SHOW server_version_num"]
    else:
        module.upgrade()
        assert bind.executed[0] == "SHOW server_version_num"
        assert len(bind.executed) == 2
        assert "CREATE TABLE" in bind.executed[1]


@pytest.fixture(scope="module")
def migrated_url() -> Iterator[str]:
    """A throwaway database built purely by running the migrations.

    Built and upgraded once for the module: every test here only reads it.
    `_normalized` creates temporary views, but inside a transaction it rolls
    back, so nothing a test does is seen by the next.
    """
    url = TEST_URL
    name = f"{url.database}_migrations"
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")

    with admin.connect() as conn:
        drop_database(conn, name)
        conn.execute(text(f'CREATE DATABASE "{name}"'))

    # hide_password=False is essential: str(url) would render it as "***".
    target = url.set(database=name).render_as_string(hide_password=False)
    try:
        _upgrade(target)
        yield target
    finally:
        with admin.connect() as conn:
            drop_database(conn, name)
        admin.dispose()


def test_migrations_match_models(migrated_url: str) -> None:
    """`alembic upgrade head` must produce exactly what the models describe.

    If this fails, a model changed without a matching migration -- generate one
    with `alembic revision --autogenerate`.
    """
    engine = create_engine(migrated_url)
    try:
        with engine.connect() as connection:
            context = MigrationContext.configure(
                connection,
                opts={"compare_type": True, "compare_server_default": True},
            )
            diff = compare_metadata(context, Base.metadata)
    finally:
        engine.dispose()

    # alembic_version is created by Alembic itself and is not in our metadata.
    meaningful = [
        entry
        for entry in diff
        if not (
            isinstance(entry, tuple)
            and len(entry) > 1
            and getattr(entry[1], "name", None) == "alembic_version"
        )
    ]
    assert meaningful == [], f"models and migrations disagree: {meaningful}"


def test_the_baseline_seeds_the_fee_kinds(migrated_url: str) -> None:
    """The baseline's rows actually load, on a database built only by it.

    `test_fee_kinds_are_seeded` (test_sales_fees_schema.py) runs against the
    `create_all`-built test database, so it passes because of conftest's own
    `_FEE_KINDS` seeding -- which mirrors `ensure_store_venue` for the same
    reason -- and would stay green even if the baseline's INSERTs were
    deleted entirely. Only a database built purely by running the migrations
    can catch that, which is what `migrated_url` is for.
    """
    engine = create_engine(migrated_url)
    try:
        with engine.connect() as connection:
            codes = set(
                connection.execute(
                    text("SELECT code FROM sales_fee_kind WHERE is_active")
                ).scalars()
            )
    finally:
        engine.dispose()

    assert codes == {
        "commission",
        "processing",
        "listing",
        "shipping_label",
        "promotion",
        "other",
    }


def test_the_catalog_migration_seeds_the_catalogs_the_json_does(
    migrated_url: str,
) -> None:
    """A database built only by the migrations has the shipped catalogs.

    The live collection gets them from the migration, a new one from either;
    the two lists must say the same, or which catalogs exist would depend on
    how the database was built.
    """
    engine = create_engine(migrated_url)
    try:
        with engine.connect() as connection:
            migrated = set(
                connection.execute(
                    text("SELECT code, label, sort_order FROM catalog")
                ).tuples()
            )
    finally:
        engine.dispose()

    shipped = json.loads(
        (Path(__file__).parent.parent / "data/reference/classification.json").read_text(
            encoding="utf-8"
        )
    )["catalog"]
    assert migrated == {(c["code"], c["label"], c["sort_order"]) for c in shipped}
    assert ("criswell", "Criswell", 10) in migrated


#: A hand-written restatement of a *subset* of the models' CHECK constraints
#: -- not generated from the models, and not a claim of completeness: the
#: models declare many more `ck_*` constraints than the 9 here. What this
#: independence buys, given how Alembic's `compare_metadata` behaves:
#:
#: - `compare_metadata` (the diff `test_migrations_match_models` runs) *does*
#:   detect an added or removed named CHECK -- `_compare_check_constraints`
#:   is a registered comparator -- so if this list only restated "does the
#:   model have one", it would add nothing over that existing test.
#: - But `compare_metadata` never compares a CHECK's *expression*:
#:   `DefaultImpl.compare_check_constraint` (`alembic/ddl/impl.py`) returns
#:   `ComparisonResult.Equal()` unconditionally, no dialect overrides it, and
#:   `_ck_constraint_sig._sig` is just `(name,)`. A migration that creates
#:   `ck_listing_lot_quantity_one` with the wrong predicate is invisible to
#:   the drift test. `test_the_migration_carries_the_listed_check_constraints`
#:   below asserts `pg_get_constraintdef` against the exact text expected,
#:   which closes that gap.
#: - And because this list is written independently of both the model and the
#:   migration, deleting a CHECK from *both* leaves `compare_metadata` looking
#:   at two sides that still agree (neither has it) -- silent -- while this
#:   test still fails, because its expectation lives in neither place.
_CHECKS_THE_SELLING_WORK_ADDED: dict[tuple[str, str], str] = {
    ("listing", "ck_listing_item_xor_lot"): (
        "CHECK (((inventory_item_id IS NULL) <> (sales_lot_id IS NULL)))"
    ),
    ("listing", "ck_listing_lot_quantity_one"): (
        "CHECK (((sales_lot_id IS NULL) OR (quantity_available <= 1)))"
    ),
    ("listing", "ck_listing_price_non_negative"): ("CHECK ((price >= (0)::numeric))"),
    ("listing", "ck_listing_quantity_non_negative"): (
        "CHECK ((quantity_available >= 0))"
    ),
    ("message", "ck_message_body_length"): (
        "CHECK (((char_length(body) >= 1) AND (char_length(body) <= 4000)))"
    ),
    ("message", "ck_message_one_subject"): (
        "CHECK ((num_nonnulls(listing_id, sales_order_id, buyer_offer_id) <= 1))"
    ),
    ("sales_order", "ck_sales_order_total_is_sum"): (
        "CHECK ((total_amount = ((subtotal_amount + shipping_amount) + tax_amount)))"
    ),
    ("sales_order_fee", "ck_sales_order_fee_non_negative"): (
        "CHECK ((amount >= (0)::numeric))"
    ),
    ("sales_order_item_share", "ck_sales_order_item_share_non_negative"): (
        "CHECK ((amount >= (0)::numeric))"
    ),
}

#: `pg_indexes.indexdef` for `uq_sales_lot_item_open`, as PostgreSQL actually
#: stores and renders it. `compare_metadata` has no handling at all for
#: `postgresql_where` (`alembic/ddl/postgresql.py`), and `_ix_constraint_sig`
#: only ever hashes `(is_unique,) + column_names` -- a migration whose partial
#: index predicate drifted from the model (`released_at IS NULL` becoming,
#: say, `released_at IS NOT NULL`) would be invisible to every other test in
#: this file, `create_all`-built `db` included.
_SALES_LOT_ITEM_OPEN_INDEXDEF = (
    "CREATE UNIQUE INDEX uq_sales_lot_item_open ON public.sales_lot_item "
    "USING btree (inventory_item_id) WHERE (released_at IS NULL)"
)


def test_the_migration_carries_the_listed_check_constraints(migrated_url: str) -> None:
    """Each hand-picked CHECK exists in the migration, with the right predicate.

    Presence alone is not enough -- see the comment above
    `_CHECKS_THE_SELLING_WORK_ADDED` for why `compare_metadata` cannot be
    trusted for either the
    expression or the "deleted from both sides" case. While built against the
    same `migrated_url` database, this also asserts `uq_sales_lot_item_open`'s
    partial-index predicate, which no comparator here checks at all.
    """
    engine = create_engine(migrated_url)
    try:
        with engine.connect() as connection:
            found = {
                (table, name): definition
                for table, name, definition in connection.execute(
                    text(
                        "SELECT rel.relname, con.conname, "
                        "pg_get_constraintdef(con.oid) FROM pg_constraint con "
                        "JOIN pg_class rel ON rel.oid = con.conrelid "
                        "WHERE con.contype = 'c'"
                    )
                ).all()
            }
            # One index, looked up by its exact name, so a scalar rather than
            # a mapping: `dict(rows)` cannot be typed (a `Row` is iterable but
            # not declared as a pair, so mypy infers `Never`) and the dict
            # comprehension that can be typed is a ruff `C416`. `None` here
            # means the migration created no such index at all, which the
            # assertion below reports as the drift it is.
            index_def = connection.execute(
                text(
                    "SELECT indexdef FROM pg_indexes "
                    "WHERE indexname = 'uq_sales_lot_item_open'"
                )
            ).scalar_one_or_none()
    finally:
        engine.dispose()

    missing = sorted(key for key in _CHECKS_THE_SELLING_WORK_ADDED if key not in found)
    assert missing == [], (
        f"constraint(s) {missing} are declared here but no migration creates "
        "them, and compare_metadata cannot see the difference"
    )

    wrong_predicate = {
        key: found[key]
        for key, expected in _CHECKS_THE_SELLING_WORK_ADDED.items()
        if found[key] != expected
    }
    assert wrong_predicate == {}, (
        f"constraint(s) exist with the wrong expression: {wrong_predicate} -- "
        "compare_metadata never compares a CHECK's predicate, only its name"
    )

    assert index_def == _SALES_LOT_ITEM_OPEN_INDEXDEF, (
        "uq_sales_lot_item_open's partial-index predicate has drifted from "
        "what the model declares -- compare_metadata does not check this"
    )


#: Every partial index, by name, as PostgreSQL renders it. `compare_metadata`
#: compares an index's columns, expressions and NULLS NOT DISTINCT but never
#: its `postgresql_where`, so a migration that writes a predicate other than
#: the model's is caught only by reading both.
_PARTIAL_INDEXES = (
    "SELECT indexname, indexdef FROM pg_indexes "
    "WHERE schemaname = 'public' AND indexdef LIKE '% WHERE %'"
)


def _partial_indexes(url: str) -> dict[str, str]:
    """Each partial index's definition in the database at `url`."""
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            return {
                str(name): str(definition)
                for name, definition in connection.execute(text(_PARTIAL_INDEXES)).all()
            }
    finally:
        engine.dispose()


def test_the_migrations_carry_every_partial_index_predicate(
    migrated_url: str, engine: Engine
) -> None:
    """Each partial index the migrations build has the model's predicate.

    `engine` is the session's test database, built from the models by
    `create_all`; the other is built by the migrations alone.
    """
    built = _partial_indexes(migrated_url)
    expected = _partial_indexes(engine.url.render_as_string(hide_password=False))

    assert "uq_friedberg_number_identity" in expected
    differing = sorted(
        name
        for name in built.keys() | expected.keys()
        if built.get(name) != expected.get(name)
    )
    assert differing == [], (
        "the migrations and the models give these partial indexes differently: "
        f"{differing}"
    )


#: Every CHECK constraint, keyed by table and name, and every generated
#: column's expression, keyed by table and column, with the column's type
#: (empty for a check) so the expression can be re-created to normalize it.
#: `compare_metadata` sees neither expression: a check's predicate is never
#: compared (see `_CHECKS_THE_SELLING_WORK_ADDED`), and a generated column is
#: compared by type alone.
_EXPRESSIONS = (
    "SELECT 'check ' || rel.relname || '.' || con.conname, rel.relname, '', "
    "pg_get_constraintdef(con.oid) FROM pg_constraint con "
    "JOIN pg_class rel ON rel.oid = con.conrelid "
    "JOIN pg_namespace n ON n.oid = rel.relnamespace "
    "WHERE n.nspname = 'public' AND con.contype = 'c' "
    "UNION ALL "
    "SELECT 'generated ' || rel.relname || '.' || a.attname, rel.relname, "
    "format_type(a.atttypid, a.atttypmod), pg_get_expr(d.adbin, d.adrelid) "
    "FROM pg_attribute a "
    "JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum "
    "JOIN pg_class rel ON rel.oid = a.attrelid "
    "JOIN pg_namespace n ON n.oid = rel.relnamespace "
    "WHERE n.nspname = 'public' AND a.attgenerated = 's' AND NOT a.attisdropped"
)


def _expressions(url: str) -> dict[str, tuple[str, str, str]]:
    """Each check's and generated column's (table, type, definition) at `url`."""
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            return {
                str(key): (str(table), str(type_), str(definition))
                for key, table, type_, definition in connection.execute(
                    text(_EXPRESSIONS)
                ).all()
            }
    finally:
        engine.dispose()


def _normalized_expressions(
    url: str, found: dict[str, tuple[str, str, str]]
) -> dict[str, str]:
    """`found`'s definitions, each re-created once in `url` and rendered again.

    The same round trip `_normalized` gives a view, for the same reason: the
    baseline holds `IN ('a', 'b')` on a varchar as printed text, which reads
    back as `ARRAY[('a'::varchar)::text, ...]`, while the test database holds
    it as parsed from the model -- one predicate, rendered two ways. A check
    is re-added `NOT VALID` (nothing is scanned) and a generated column re-added
    beside the original, inside a transaction that is rolled back.
    """
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            out = {}
            for key, (table, type_, definition) in found.items():
                if key.startswith("check "):
                    connection.execute(
                        text(
                            f'ALTER TABLE "{table}" ADD CONSTRAINT _normalized '
                            f"{definition} NOT VALID"
                        )
                    )
                    rendered = connection.execute(
                        text(
                            "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                            "WHERE conname = '_normalized' "
                            "AND conrelid = CAST(:t AS regclass)"
                        ),
                        {"t": table},
                    ).scalar_one()
                    connection.execute(
                        text(f'ALTER TABLE "{table}" DROP CONSTRAINT _normalized')
                    )
                    out[key] = str(rendered).removesuffix(" NOT VALID")
                else:
                    connection.execute(
                        text(
                            f'ALTER TABLE "{table}" ADD COLUMN _normalized {type_} '
                            f"GENERATED ALWAYS AS ({definition}) STORED"
                        )
                    )
                    rendered = connection.execute(
                        text(
                            "SELECT pg_get_expr(d.adbin, d.adrelid) "
                            "FROM pg_attrdef d JOIN pg_attribute a "
                            "ON a.attrelid = d.adrelid AND a.attnum = d.adnum "
                            "WHERE a.attname = '_normalized' "
                            "AND a.attrelid = CAST(:t AS regclass)"
                        ),
                        {"t": table},
                    ).scalar_one()
                    connection.execute(
                        text(f'ALTER TABLE "{table}" DROP COLUMN _normalized')
                    )
                    out[key] = str(rendered)
            connection.rollback()
            return out
    finally:
        engine.dispose()


def test_the_migrations_carry_every_check_and_generated_expression(
    migrated_url: str, engine: Engine
) -> None:
    """Each CHECK and generated column the migrations build is the model's.

    `engine` is the session's test database, built from the models by
    `create_all`; the other is built by the migrations alone. Both sides are
    normalized in the migrated database, whose tables are the same. A name
    or column present on one side only is reported too, though
    `test_migrations_match_models` would also catch it.
    """
    built = _normalized_expressions(migrated_url, _expressions(migrated_url))
    expected = _normalized_expressions(
        migrated_url,
        _expressions(engine.url.render_as_string(hide_password=False)),
    )

    assert "check listing.ck_listing_item_xor_lot" in expected
    assert "generated inventory_item.total_cost" in expected
    differing = sorted(
        key
        for key in built.keys() | expected.keys()
        if built.get(key) != expected.get(key)
    )
    assert differing == [], (
        "the migrations and the models give these expressions differently: "
        f"{[(key, built.get(key), expected.get(key)) for key in differing]}"
    )


#: The database objects outside `Base.metadata` whose definitions matter:
#: the four views, `grade_display()`, which three of them call, and
#: `item_code_format()`, which the item code's default calls.
_DEFINITIONS = (
    "SELECT 'view ' || c.relname, pg_get_viewdef(c.oid) FROM pg_class c "
    "JOIN pg_namespace n ON n.oid = c.relnamespace "
    "WHERE n.nspname = 'public' AND c.relkind = 'v' "
    "UNION ALL "
    "SELECT 'function ' || p.proname, pg_get_functiondef(p.oid) FROM pg_proc p "
    "JOIN pg_namespace n ON n.oid = p.pronamespace "
    "WHERE n.nspname = 'public' AND p.prokind = 'f' "
    "AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = p.oid "
    "AND d.deptype = 'e')"
)


def _definitions(url: str) -> dict[str, str]:
    """Each view's and function's definition, as PostgreSQL renders it."""
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            return {
                str(name): str(definition)
                for name, definition in connection.execute(text(_DEFINITIONS)).all()
            }
    finally:
        engine.dispose()


def _normalized(url: str, found: dict[str, str]) -> dict[str, str]:
    """`found` with each view re-created once and rendered again.

    PostgreSQL stores `x IN ('a', 'b')` on a varchar as
    `(ARRAY['a'::varchar, ...])::text[]`, but the text it prints for that
    reads back as `ARRAY[('a'::varchar)::text, ...]` -- the same predicate,
    rendered differently. The baseline was made from printed text and the
    test database from `views.py`, so both sides pass through one round trip
    here, inside a transaction that is rolled back.
    """
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            out = {}
            for name, definition in found.items():
                if name.startswith("view "):
                    connection.execute(
                        text(f"CREATE TEMP VIEW _normalized AS {definition}")
                    )
                    definition = connection.execute(
                        text("SELECT pg_get_viewdef('_normalized'::regclass)")
                    ).scalar_one()
                    connection.execute(text("DROP VIEW _normalized"))
                out[name] = definition
            connection.rollback()
            return out
    finally:
        engine.dispose()


def test_the_baseline_views_and_functions_are_the_apps(
    migrated_url: str, engine: Engine
) -> None:
    """The baseline's views and `grade_display()` equal what the app defines.

    The test database is built from `app.models.views` and
    `app.grades.GRADE_DISPLAY_SQL`; the real one from the baseline's frozen
    SQL. `compare_metadata` sees neither views nor functions, so without this
    a view edited in `views.py` with no migration would pass every test and
    never reach the real database.
    """
    # `engine` is the session's test database, built from the app's own
    # definitions by conftest. Both sides are normalized in the migrated
    # database, whose tables are the same.
    built = _normalized(migrated_url, _definitions(migrated_url))
    expected = _normalized(
        migrated_url,
        _definitions(engine.url.render_as_string(hide_password=False)),
    )

    assert {f"view {name}" for name in ALL_VIEWS} <= set(built)
    differing = sorted(
        name
        for name in built.keys() | expected.keys()
        if built.get(name) != expected.get(name)
    )
    assert differing == [], (
        f"the migrations and the app define these differently: {differing}"
    )


# ---------------------------------------------------------------------------
# Verified email, order totals and the mail outbox
# ---------------------------------------------------------------------------

STORE_ACCOUNTS_BEFORE = "a6e3c9f2d7b4"


def _config(url: str) -> Config:
    """Alembic's configuration, aimed at the database at `url` and no other."""
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    config.set_main_option("sqlalchemy.url", url)
    return config


@pytest.fixture
def before_store_accounts() -> Iterator[str]:
    """A throwaway database at the revision before the store accounts.

    It holds one login and one order of 42.50, written as that revision's
    schema allowed, for the upgrade to carry forward.
    """
    name = f"{TEST_URL.database}_store_accounts"
    admin = create_engine(
        TEST_URL.set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    with admin.connect() as conn:
        drop_database(conn, name)
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = TEST_URL.set(database=name).render_as_string(hide_password=False)
    try:
        upgrade(_config(url), STORE_ACCOUNTS_BEFORE)
        engine = create_engine(url)
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users (email, full_name, hashed_password, role, "
                    "is_active, token_version, created_at) "
                    "VALUES ('old@example.com', '', 'x', 'customer', true, 1, now())"
                )
            )
            ids = {
                table: conn.execute(
                    text(
                        f"INSERT INTO {table} (code, label, sort_order, is_active, "
                        "source) VALUES ('t', 't', 0, true, 'manual') RETURNING id"
                    )
                ).scalar_one()
                for table in ("sales_venue_kind", "sales_order_status")
            }
            venue = conn.execute(
                text(
                    "INSERT INTO sales_venue (code, name, sales_venue_kind_id, "
                    "created_at, updated_at) VALUES ('t', 't', :kind, now(), now()) "
                    "RETURNING id"
                ),
                {"kind": ids["sales_venue_kind"]},
            ).scalar_one()
            customer = conn.execute(
                text(
                    "INSERT INTO customer (display_name, created_at, updated_at) "
                    "VALUES ('Old Buyer', now(), now()) RETURNING id"
                )
            ).scalar_one()
            conn.execute(
                text(
                    "INSERT INTO sales_order (customer_id, sales_order_status_id, "
                    "sales_venue_id, total_amount, placed_at, created_at, "
                    "updated_at) VALUES (:c, :s, :v, 42.50, now(), now(), now())"
                ),
                {"c": customer, "s": ids["sales_order_status"], "v": venue},
            )
        engine.dispose()
        yield url
    finally:
        with admin.connect() as conn:
            drop_database(conn, name)
        admin.dispose()


def _scalar_row(url: str, sql: str) -> tuple[object, ...]:
    """The one row `sql` returns from the database at `url`."""
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            return tuple(conn.execute(text(sql)).one())
    finally:
        engine.dispose()


def test_store_accounts_upgrade_marks_existing_users_verified(
    before_store_accounts: str,
) -> None:
    """A login made before verification existed is not locked out by it."""
    upgrade(_config(before_store_accounts), "head")

    (verified,) = _scalar_row(
        before_store_accounts,
        "SELECT email_verified_at IS NOT NULL FROM users "
        "WHERE email = 'old@example.com'",
    )
    assert verified is True


def test_store_accounts_upgrade_fills_subtotals(before_store_accounts: str) -> None:
    """An existing order's whole total becomes its subtotal."""
    upgrade(_config(before_store_accounts), "head")

    row = _scalar_row(
        before_store_accounts,
        "SELECT subtotal_amount, shipping_amount, tax_amount, total_amount "
        "FROM sales_order",
    )
    assert [str(value) for value in row] == ["42.50", "0.00", "0.00", "42.50"]


def test_orders_are_numbered_from_10001(before_store_accounts: str) -> None:
    """The next order is 10001; one already placed keeps its number."""
    upgrade(_config(before_store_accounts), "head")

    row = _scalar_row(
        before_store_accounts,
        "SELECT max(id), nextval('sales_order_id_seq') FROM sales_order",
    )
    assert row == (1, FIRST_ORDER_NUMBER)


def test_an_order_counter_past_10001_is_not_moved_back(
    before_store_accounts: str,
) -> None:
    """Moved back, it would give a new order a number already used."""
    engine = create_engine(before_store_accounts)
    try:
        with engine.begin() as conn:
            conn.execute(text("SELECT setval('sales_order_id_seq', 20000)"))
    finally:
        engine.dispose()

    upgrade(_config(before_store_accounts), "head")

    row = _scalar_row(before_store_accounts, "SELECT nextval('sales_order_id_seq')")
    assert row == (20001,)


def test_the_total_must_be_the_sum(before_store_accounts: str) -> None:
    """The database refuses a total that is not subtotal, shipping and tax."""
    upgrade(_config(before_store_accounts), "head")

    engine = create_engine(before_store_accounts)
    try:
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(text("UPDATE sales_order SET tax_amount = 1.00"))
        with engine.begin() as conn:
            conn.execute(
                text("UPDATE sales_order SET tax_amount = 1.00, total_amount = 43.50")
            )
    finally:
        engine.dispose()


def test_store_accounts_downgrade_round_trips(before_store_accounts: str) -> None:
    """A downgrade removes all of it, and the upgrade can be made again."""
    config = _config(before_store_accounts)
    upgrade(config, "head")
    downgrade(config, STORE_ACCOUNTS_BEFORE)

    engine = create_engine(before_store_accounts)
    try:
        inspector = inspect(engine)
        assert "outbound_mail" not in inspector.get_table_names()
        assert "email_verified_at" not in {
            column["name"] for column in inspector.get_columns("users")
        }
        assert "subtotal_amount" not in {
            column["name"] for column in inspector.get_columns("sales_order")
        }
    finally:
        engine.dispose()

    upgrade(config, "head")
    assert _scalar_row(before_store_accounts, "SELECT count(*) FROM outbound_mail") == (
        0,
    )


# ---------------------------------------------------------------------------
# PayPal payments
# ---------------------------------------------------------------------------

PAYMENTS_BEFORE = "d9a4e6b1c8f3"
PAYMENT_TABLES = {
    "payment",
    "payment_refund",
    "payment_dispute",
    "saved_payment_method",
    "paypal_webhook_event",
}


@pytest.fixture
def before_payments() -> Iterator[str]:
    """A throwaway database at the revision before the payment tables."""
    name = f"{TEST_URL.database}_payments"
    admin = create_engine(
        TEST_URL.set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    with admin.connect() as conn:
        drop_database(conn, name)
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = TEST_URL.set(database=name).render_as_string(hide_password=False)
    try:
        upgrade(_config(url), PAYMENTS_BEFORE)
        yield url
    finally:
        with admin.connect() as conn:
            drop_database(conn, name)
        admin.dispose()


def _history_of_every_kind(engine: Engine) -> None:
    """Write one order with a `status` history row and one of each new kind."""
    with engine.begin() as conn:
        ids = {
            table: conn.execute(
                text(
                    f"INSERT INTO {table} (code, label, sort_order, is_active, "
                    "source) VALUES ('t', 't', 0, true, 'manual') RETURNING id"
                )
            ).scalar_one()
            for table in ("sales_venue_kind", "sales_order_status")
        }
        venue = conn.execute(
            text(
                "INSERT INTO sales_venue (code, name, sales_venue_kind_id, "
                "created_at, updated_at) VALUES ('t', 't', :kind, now(), now()) "
                "RETURNING id"
            ),
            {"kind": ids["sales_venue_kind"]},
        ).scalar_one()
        customer = conn.execute(
            text(
                "INSERT INTO customer (display_name, created_at, updated_at) "
                "VALUES ('Buyer', now(), now()) RETURNING id"
            )
        ).scalar_one()
        order = conn.execute(
            text(
                "INSERT INTO sales_order (customer_id, sales_order_status_id, "
                "sales_venue_id, placed_at, created_at, updated_at) "
                "VALUES (:c, :s, :v, now(), now(), now()) RETURNING id"
            ),
            {"c": customer, "s": ids["sales_order_status"], "v": venue},
        ).scalar_one()
        for kind in ("status", "payment", "refund", "dispute", "attention"):
            conn.execute(
                text(
                    "INSERT INTO sales_order_change (sales_order_id, changed_at, "
                    "change, to_value) VALUES (:o, now(), :k, 'x')"
                ),
                {"o": order, "k": kind},
            )


def test_payments_downgrade_round_trips(before_payments: str) -> None:
    """A downgrade removes the tables and columns; the upgrade can be redone."""
    config = _config(before_payments)
    upgrade(config, "head")

    engine = create_engine(before_payments)
    try:
        inspector = inspect(engine)
        assert set(inspector.get_table_names()) >= PAYMENT_TABLES
        payment_columns = {
            column["name"]: column for column in inspector.get_columns("payment")
        }
        assert payment_columns["display_hint"]["nullable"] is True
        assert payment_columns["capture_pending_at"]["nullable"] is True
        for counter in ("capture_attempts", "refund_attempts"):
            assert payment_columns[counter]["nullable"] is False
            assert payment_columns[counter]["default"] == "0"
        assert "paypal_customer_id" in {
            column["name"] for column in inspector.get_columns("customer")
        }
        assert "attention" in {
            column["name"] for column in inspector.get_columns("sales_order")
        }
        _history_of_every_kind(engine)
    finally:
        engine.dispose()

    downgrade(config, PAYMENTS_BEFORE)

    engine = create_engine(before_payments)
    try:
        inspector = inspect(engine)
        assert not PAYMENT_TABLES & set(inspector.get_table_names())
        # Only the release-1 kinds are left, so release-1 code reads them all.
        with engine.connect() as conn:
            left = conn.execute(
                text("SELECT change::text FROM sales_order_change ORDER BY id")
            ).scalars()
            assert list(left) == ["status"]
        assert "paypal_customer_id" not in {
            column["name"] for column in inspector.get_columns("customer")
        }
        assert "attention" not in {
            column["name"] for column in inspector.get_columns("sales_order")
        }
    finally:
        engine.dispose()

    upgrade(config, "head")
    assert _scalar_row(before_payments, "SELECT count(*) FROM payment") == (0,)
    (kinds,) = _scalar_row(
        before_payments,
        "SELECT string_agg(e::text, ',') FROM "
        "unnest(enum_range(NULL::sales_order_change_kind)) AS e",
    )
    assert isinstance(kinds, str)
    for kind in ("payment", "refund", "dispute", "attention"):
        assert kind in kinds.split(",")


# ---------------------------------------------------------------------------
# Messages
# ---------------------------------------------------------------------------

MESSAGES_BEFORE = "e3b7d1a9c5f2"


@pytest.fixture
def before_messages() -> Iterator[str]:
    """A throwaway database at the revision before the message tables."""
    name = f"{TEST_URL.database}_messages"
    admin = create_engine(
        TEST_URL.set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    with admin.connect() as conn:
        drop_database(conn, name)
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = TEST_URL.set(database=name).render_as_string(hide_password=False)
    try:
        upgrade(_config(url), MESSAGES_BEFORE)
        yield url
    finally:
        with admin.connect() as conn:
            drop_database(conn, name)
        admin.dispose()


def test_messages_downgrade_round_trips(before_messages: str) -> None:
    """A downgrade leaves no table, column or check; the upgrade can be redone."""
    config = _config(before_messages)
    upgrade(config, "head")

    engine = create_engine(before_messages)
    try:
        inspector = inspect(engine)
        assert {"conversation", "message"} <= set(inspector.get_table_names())
        blocked = {c["name"]: c for c in inspector.get_columns("customer")}[
            "blocked_at"
        ]
        assert blocked["nullable"] is True
        checks = {c["name"] for c in inspector.get_check_constraints("message")}
        assert checks == {"ck_message_body_length", "ck_message_one_subject"}
        indexes = {i["name"] for i in inspector.get_indexes("message")}
        assert "ix_message_conversation_id_id" in indexes
        uniques = {u["name"] for u in inspector.get_unique_constraints("conversation")}
        assert "uq_conversation_customer" in uniques
    finally:
        engine.dispose()

    downgrade(config, MESSAGES_BEFORE)

    engine = create_engine(before_messages)
    try:
        inspector = inspect(engine)
        assert not {"conversation", "message"} & set(inspector.get_table_names())
        assert "blocked_at" not in {
            column["name"] for column in inspector.get_columns("customer")
        }
    finally:
        engine.dispose()

    upgrade(config, "head")
    assert _scalar_row(before_messages, "SELECT count(*) FROM message") == (0,)


# ---------------------------------------------------------------------------
# A National's bank and charter
# ---------------------------------------------------------------------------

BANK_FIELDS_BEFORE = "b7d2e4f8a1c3"
BANK_COLUMNS = {"charter_number", "bank_name", "bank_town"}


@pytest.fixture
def before_bank_fields() -> Iterator[str]:
    """A throwaway database at the revision before a note's bank fields."""
    name = f"{TEST_URL.database}_bank_fields"
    admin = create_engine(
        TEST_URL.set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    with admin.connect() as conn:
        drop_database(conn, name)
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = TEST_URL.set(database=name).render_as_string(hide_password=False)
    try:
        upgrade(_config(url), BANK_FIELDS_BEFORE)
        yield url
    finally:
        with admin.connect() as conn:
            drop_database(conn, name)
        admin.dispose()


def test_bank_fields_downgrade_round_trips(before_bank_fields: str) -> None:
    """The upgrade adds the three columns and the charter's range; down removes them."""
    config = _config(before_bank_fields)
    upgrade(config, "head")

    engine = create_engine(before_bank_fields)
    try:
        inspector = inspect(engine)
        columns = {c["name"]: c for c in inspector.get_columns("currency_detail")}
        assert set(columns) >= BANK_COLUMNS
        assert all(columns[name]["nullable"] for name in BANK_COLUMNS)
        assert str(columns["bank_name"]["type"]) == "VARCHAR(200)"
        assert str(columns["bank_town"]["type"]) == "VARCHAR(100)"
        checks = {c["name"] for c in inspector.get_check_constraints("currency_detail")}
        assert "ck_currency_detail_charter_number" in checks
    finally:
        engine.dispose()

    downgrade(config, BANK_FIELDS_BEFORE)

    engine = create_engine(before_bank_fields)
    try:
        inspector = inspect(engine)
        left = {c["name"] for c in inspector.get_columns("currency_detail")}
        assert not BANK_COLUMNS & left
        checks = {c["name"] for c in inspector.get_check_constraints("currency_detail")}
        assert "ck_currency_detail_charter_number" not in checks
    finally:
        engine.dispose()

    upgrade(config, "head")


# ---------------------------------------------------------------------------
# A listing's discount
# ---------------------------------------------------------------------------

DISCOUNT_BEFORE = "c6a9e3f1d5b7"
DISCOUNT_COLUMNS = {"discount_price", "discount_starts", "discount_ends"}


@pytest.fixture
def before_discount() -> Iterator[str]:
    """A throwaway database at the revision before a listing's discount."""
    name = f"{TEST_URL.database}_discount"
    admin = create_engine(
        TEST_URL.set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    with admin.connect() as conn:
        drop_database(conn, name)
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = TEST_URL.set(database=name).render_as_string(hide_password=False)
    try:
        upgrade(_config(url), DISCOUNT_BEFORE)
        yield url
    finally:
        with admin.connect() as conn:
            drop_database(conn, name)
        admin.dispose()


def test_discount_downgrade_round_trips(before_discount: str) -> None:
    """The upgrade adds the three columns and their check; down removes them."""
    config = _config(before_discount)
    upgrade(config, "head")

    engine = create_engine(before_discount)
    try:
        inspector = inspect(engine)
        columns = {c["name"]: c for c in inspector.get_columns("listing")}
        assert set(columns) >= DISCOUNT_COLUMNS
        assert all(columns[name]["nullable"] for name in DISCOUNT_COLUMNS)
        assert str(columns["discount_price"]["type"]) == "NUMERIC(12, 2)"
        assert str(columns["discount_starts"]["type"]) == "DATE"
        checks = {c["name"] for c in inspector.get_check_constraints("listing")}
        assert "ck_listing_discount" in checks
    finally:
        engine.dispose()

    downgrade(config, DISCOUNT_BEFORE)

    engine = create_engine(before_discount)
    try:
        inspector = inspect(engine)
        left = {c["name"] for c in inspector.get_columns("listing")}
        assert not DISCOUNT_COLUMNS & left
        checks = {c["name"] for c in inspector.get_check_constraints("listing")}
        assert "ck_listing_discount" not in checks
    finally:
        engine.dispose()

    upgrade(config, "head")


# ---------------------------------------------------------------------------
# Buyer offers
# ---------------------------------------------------------------------------

BUYER_OFFERS_BEFORE = "d4b8e2a6c9f1"


@pytest.fixture
def before_buyer_offers() -> Iterator[str]:
    """A throwaway database at the revision before the buyer offers."""
    name = f"{TEST_URL.database}_buyer_offers"
    admin = create_engine(
        TEST_URL.set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    with admin.connect() as conn:
        drop_database(conn, name)
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = TEST_URL.set(database=name).render_as_string(hide_password=False)
    try:
        upgrade(_config(url), BUYER_OFFERS_BEFORE)
        yield url
    finally:
        with admin.connect() as conn:
            drop_database(conn, name)
        admin.dispose()


def test_buyer_offers_downgrade_round_trips(before_buyer_offers: str) -> None:
    """A downgrade leaves no table, column, enum or wider check; up can be redone."""
    config = _config(before_buyer_offers)
    upgrade(config, "head")
    assert _scalar_row(before_buyer_offers, "SELECT count(*) FROM buyer_offer") == (0,)
    (kinds,) = _scalar_row(
        before_buyer_offers,
        "SELECT string_agg(e::text, ',') FROM "
        "unnest(enum_range(NULL::sales_order_change_kind)) AS e",
    )
    assert isinstance(kinds, str)
    assert "offer" in kinds.split(",")
    (token_nullable,) = _scalar_row(
        before_buyer_offers,
        "SELECT is_nullable FROM information_schema.columns "
        "WHERE table_name = 'payment' AND column_name = 'paypal_token_id'",
    )
    assert token_nullable == "YES"

    downgrade(config, BUYER_OFFERS_BEFORE)

    engine = create_engine(before_buyer_offers)
    try:
        inspector = inspect(engine)
        assert not {"buyer_offer", "buyer_offer_step"} & set(
            inspector.get_table_names()
        )
        assert "accepts_offers" not in {
            c["name"] for c in inspector.get_columns("listing")
        }
        assert "buyer_offer_id" not in {
            c["name"] for c in inspector.get_columns("message")
        }
        assert "paypal_token_id" not in {
            c["name"] for c in inspector.get_columns("payment")
        }
        with engine.connect() as connection:
            assert (
                connection.execute(
                    text("SELECT count(*) FROM pg_type WHERE typname = :n"),
                    {"n": "buyer_offer_status"},
                ).scalar_one()
                == 0
            )
            definition = connection.execute(
                text(
                    "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                    "WHERE conname = 'ck_message_one_subject'"
                )
            ).scalar_one()
        assert "buyer_offer_id" not in definition
    finally:
        engine.dispose()

    upgrade(config, "head")
