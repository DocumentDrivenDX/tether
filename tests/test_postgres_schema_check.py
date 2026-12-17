"""Every transaction checks the whole schema in one statement, also on a warm connection."""

from contextlib import asynccontextmanager
from uuid import uuid4

import pytest
from postgres_support import database as database
from postgres_support import postgres_server as postgres_server
from psycopg import AsyncCursor, sql

from tether.stores.postgres import DatabaseRoot
from tether.types.storage import IntegrityError

pytestmark = pytest.mark.anyio

# psycopg prepares a statement after five executions; a prepared check must still see each change.
WARM = 8


@pytest.fixture
def anyio_backend():
    return "asyncio"


async def nothing(connection):
    return None


@asynccontextmanager
async def held(h):
    """A root whose every transaction uses one connection, and that connection."""
    async with h.pool.connection() as connection:

        @asynccontextmanager
        async def source(actor, session_id):
            yield connection

        await connection.set_autocommit(True)
        root = await DatabaseRoot.open(source, actor=h.actor, schema=h.schema)
        try:
            yield root, connection
        finally:
            assert await root.aclose()
            await connection.execute("RESET synchronous_commit")
            await connection.set_autocommit(False)


async def test_each_transaction_sends_one_check_statement(database, monkeypatch):
    h = database
    statements = []
    original = AsyncCursor.execute

    async def counted(self, query, *args, **kwargs):
        statements.append(query)
        return await original(self, query, *args, **kwargs)

    monkeypatch.setattr(AsyncCursor, "execute", counted)
    for count in range(1, WARM):
        await h.root.run(h.actor, None, nothing)
        assert len(statements) == count


DRIFT = {
    "metadata_dropped": (sql.SQL("DROP TABLE {}.metadata"), "database_schema_mismatch"),
    "metadata_type": (
        sql.SQL("ALTER TABLE {}.metadata ALTER COLUMN namespace TYPE text"),
        "database_schema_mismatch",
    ),
    "metadata_column": (
        sql.SQL("ALTER TABLE {}.metadata DROP COLUMN checksum"),
        "database_schema_mismatch",
    ),
    "metadata_empty": (sql.SQL("DELETE FROM {}.metadata"), "database_revision_mismatch"),
    "revision": (sql.SQL("UPDATE {}.metadata SET revision=900"), "database_revision_mismatch"),
    "checksum": (sql.SQL("UPDATE {}.metadata SET checksum='x'"), "database_revision_mismatch"),
    "namespace": (
        sql.SQL("UPDATE {}.metadata SET namespace=gen_random_uuid()"),
        "database_namespace_mismatch",
    ),
    "history_unlogged": (
        sql.SQL("ALTER TABLE {}.history SET UNLOGGED"),
        "database_schema_mismatch",
    ),
    "execution_dropped": (sql.SQL("DROP TABLE {}.pending"), "database_schema_mismatch"),
    "execution_constraint": (
        sql.SQL("ALTER TABLE {}.sessions DROP CONSTRAINT sessions_owner_ref_key"),
        "database_schema_mismatch",
    ),
}


@pytest.mark.parametrize("drift", list(DRIFT))
async def test_change_under_a_warm_connection_refuses_the_next_transaction(database, drift):
    h = database
    statement, reason = DRIFT[drift]
    ran = []

    async def operation(connection):
        ran.append(connection)

    async with held(h) as (root, _):
        for _ in range(WARM):
            await root.run(h.actor, None, operation)
        async with h.pool.connection() as other:
            await other.execute(statement.format(sql.Identifier(h.schema)))
        for _ in range(2):
            with pytest.raises(IntegrityError, match=reason):
                await root.run(h.actor, None, operation, write=True)
        assert len(ran) == WARM


async def test_durability_setting_is_checked_in_every_transaction(database):
    h = database
    async with held(h) as (root, connection):
        for _ in range(WARM):
            await root.run(h.actor, None, nothing)
        await connection.execute("SET synchronous_commit=off")
        with pytest.raises(IntegrityError, match="unsupported_database_durability"):
            await root.run(h.actor, None, nothing)
        await connection.execute("SET synchronous_commit=on")
        await root.run(h.actor, None, nothing)


async def test_missing_schema_is_a_schema_mismatch(database):
    h = database
    with pytest.raises(IntegrityError, match="database_schema_mismatch"):
        await DatabaseRoot.open(h.source, actor=h.actor, schema="absent_" + uuid4().hex)
