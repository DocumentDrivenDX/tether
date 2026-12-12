"""Explicit maintenance acquisition identity with separately scoped row ownership."""

import logging
from datetime import datetime

from psycopg import Rollback, errors, sql

from tether.types.canonical import canonical
from tether.types.execution import Actor, EntryConflict, WorkerOutstanding, copy_actor
from tether.types.storage import IntegrityError, RecoveredTurn, StoreError

from .leases import Leases
from .root import DatabaseRoot
from .rows import Connection

_log = logging.getLogger(__name__)
# Raised while handling one row, but about the database or the row's whole owner.
_NOT_ONE_ROW = frozenset({("database_clock_integrity",), ("owner_head_integrity",)})
_ROW_ERRORS = (StoreError, EntryConflict, ValueError, errors.IntegrityError)
# A key is the stored (owner, id) bytes, so a pass can move past one that does not decode.
Key = tuple[bytes, bytes]


class Recovery:
    def __init__(self, root: DatabaseRoot, actor: Actor, *, owner: str | None = None) -> None:
        root.check_open()
        self.root, self.actor, self.owner = root, copy_actor(actor), owner

    async def candidates(
        self,
        connection: Connection,
        now: datetime,
        maximum: int,
        after: Key | None = None,
        *,
        fitting: bool = False,
    ) -> tuple[tuple[Key, ...], int]:
        """Return the keys inside both bounds, and how many rows the query saw."""
        where = sql.SQL("") if self.owner is None else sql.SQL(" AND owner=%s")
        params: tuple[object, ...] = () if self.owner is None else (self.owner.encode(),)
        if after is not None:
            where += sql.SQL(" AND (owner,id)>(%s,%s)")
            params += after
        if fitting:
            # A key over the byte bound could never be read; leave it out of small passes.
            where += sql.SQL(" AND octet_length(owner)+octet_length(id)<=%s")
            params += (self.root.limits.max_batch_bytes,)
        cursor = await connection.execute(
            sql.SQL(
                "WITH selected AS (SELECT owner,id FROM {} WHERE "
                "(lease_until<=%s OR (lease_until IS NULL AND status='running')) {} "
                "ORDER BY owner,id LIMIT %s), bounded AS (SELECT *,"
                "row_number() OVER (ORDER BY owner,id) AS ordinal, "
                "sum(octet_length(owner)+octet_length(id)) OVER (ORDER BY owner,id) AS size "
                "FROM selected) SELECT CASE WHEN size<=%s THEN owner END, "
                "CASE WHEN size<=%s THEN id END FROM bounded WHERE ordinal<=COALESCE("
                "(SELECT min(ordinal) FROM bounded WHERE size>%s),%s) ORDER BY ordinal"
            ).format(sql.Identifier(self.root.schema, "sessions"), where),
            (now, *params, maximum + 1, *([self.root.limits.max_batch_bytes] * 3), maximum + 1),
        )
        rows = await cursor.fetchall()
        result: list[Key] = []
        for owner, sid in rows[:maximum]:
            if not isinstance(owner, bytes) or not isinstance(sid, bytes):
                break
            result.append((owner, sid))
        return tuple(result), len(rows)

    async def _recover_row(
        self, connection: Connection, key: Key, at: datetime, room: int
    ) -> tuple[RecoveredTurn | None, int]:
        """Recover one row in a savepoint; a size over `room` means it was rolled back."""
        recovered, size = None, 0
        try:
            async with connection.transaction():
                scoped = Leases(self.root, self.actor, owner=key[0].decode())
                recovered = await scoped.recover_locked(connection, key[1].decode(), at)
                if recovered is not None:
                    size = len(canonical(recovered.model_dump(mode="json")))
                    if size > room:
                        raise Rollback
        except WorkerOutstanding:
            return None, 0
        except _ROW_ERRORS as error:
            if error.args in _NOT_ONE_ROW:
                raise
            _skipped(key[1], error)
            return None, 0
        return recovered, size

    async def recover_batch(
        self, *, now: datetime, after: Key | None, limit: int
    ) -> tuple[tuple[RecoveredTurn, ...], Key | None]:
        """Recover a bounded prefix past `after`, leaving busy sessions for a later pass.

        A failure that belongs to one row is logged and that row is left unchanged.
        The returned cursor is None once the end is reached, so the next pass starts over.
        """
        if now.tzinfo is None:
            raise ValueError("invalid_recovery_datetime")
        maximum = min(limit, self.root.limits.page_limit)

        async def recover(
            connection: Connection,
        ) -> tuple[tuple[RecoveredTurn, ...], Key | None]:
            at = min(now, await Leases(self.root, self.actor).clock(connection))
            keys, seen = await self.candidates(connection, at, maximum, after, fitting=True)
            values: list[RecoveredTurn] = []
            used, last = 0, after
            for key in keys:
                room = self.root.limits.max_batch_bytes - used
                recovered, size = await self._recover_row(connection, key, at, room)
                if size > room:
                    if values:
                        return tuple(values), last
                    _skipped(key[1], StoreError("recovery_result_bytes"))
                elif recovered is not None:
                    values.append(recovered)
                    used += size
                last = key
            return tuple(values), last if seen > len(keys) else None

        return await self.root.run(self.actor, None, recover, write=True)

    async def recover(self, *, now: datetime) -> tuple[RecoveredTurn, ...]:
        if now.tzinfo is None:
            raise ValueError("invalid_recovery_datetime")

        async def recover(connection: Connection) -> tuple[RecoveredTurn, ...]:
            clock = Leases(self.root, self.actor)
            at = min(now, await clock.clock(connection))
            maximum = self.root.limits.page_limit
            keys, seen = await self.candidates(connection, at, maximum)
            if seen > maximum:
                raise StoreError("recovery_candidate_count")
            if seen > len(keys):
                raise StoreError("recovery_candidate_bytes")
            try:
                candidates = [(owner.decode(), sid.decode()) for owner, sid in keys]
            except UnicodeDecodeError:
                raise IntegrityError("recovery_candidate_integrity") from None
            values: list[RecoveredTurn] = []
            used = 0
            for owner, sid in candidates:
                scoped = Leases(self.root, self.actor, owner=owner)
                recovered = await scoped.recover_locked(connection, sid, at)
                if recovered is not None:
                    used += len(canonical(recovered.model_dump(mode="json")))
                    if used > self.root.limits.max_batch_bytes:
                        raise StoreError("recovery_result_bytes")
                    values.append(recovered)
            return tuple(values)

        return await self.root.run(self.actor, None, recover, write=True)


def _skipped(session: bytes, error: Exception) -> None:
    _log.warning(
        "recovery_row_skipped session=%s error=%s",
        session.decode(errors="backslashreplace"),
        type(error).__name__,
    )
