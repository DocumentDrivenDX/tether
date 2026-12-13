"""Child process for SQLite lease, crash, and schema proofs. Invented data only."""

from __future__ import annotations

import asyncio
import json
import sys
import threading
from pathlib import Path
from typing import Any

from tether.stores.sqlite import SqliteStore
from tether.types.execution import NewEntry
from tether.types.storage import StoreError, TurnInProgress

OWNER = "fabricated-owner"


def emit(value: dict[str, object]) -> None:
    print(json.dumps(value), flush=True)


async def read_command() -> dict[str, Any]:
    line = await asyncio.to_thread(sys.stdin.readline)
    if not line:
        return {"op": "quit"}
    value = json.loads(line)
    if not isinstance(value, dict):
        raise RuntimeError("sqlite_child_command")
    return value


async def open_file(path: Path) -> None:
    try:
        store = await SqliteStore.open(path)
    except StoreError as error:
        emit({"event": "refused", "error": type(error).__name__, "message": str(error)})
        return
    await store.aclose()
    emit({"event": "opened"})


async def held(handle: Any) -> None:
    while True:
        command = await read_command()
        op = command.get("op")
        if op == "heartbeat":
            await handle.heartbeat()
            emit({"event": "heartbeat"})
        elif op == "release":
            return
        else:
            raise RuntimeError("sqlite_child_command")


async def compete(path: Path, session_id: str) -> None:
    store = await SqliteStore.open(path)
    try:
        while True:
            try:
                async with store.turn(session_id, OWNER, turn_id="contender") as handle:
                    emit({"event": "held"})
                    await held(handle)
                    emit({"event": "released"})
                    return
            except TurnInProgress:
                emit({"event": "refused"})
                if (await read_command()).get("op") != "retry":
                    return
    finally:
        await store.aclose()


def hold_commit() -> None:
    emit({"event": "holding", "key": "inflight"})
    threading.Event().wait()


async def write_until_killed(path: Path, session_id: str) -> None:
    store = await SqliteStore.open(path)
    try:
        async with store.turn(session_id, OWNER, turn_id="writer") as handle:
            await handle.append([NewEntry(kind="turn_started", turn_id="writer", key="start")])
            for key in ("alpha", "beta", "gamma"):
                await handle.append([NewEntry(kind="message", turn_id="writer", key=key)])
                emit({"event": "committed", "key": key})
            store._before_commit = hold_commit
            await handle.append([NewEntry(kind="message", turn_id="writer", key="inflight")])
    finally:
        await store.aclose()


async def follow(path: Path, session_id: str) -> None:
    store = await SqliteStore.open(path)
    try:
        position = await store.watermark(OWNER)
        emit({"event": "following", "since": position})
        async for change in store.changes(OWNER, session_id=session_id, since=position):
            emit({"event": "change", "seq": change.seq, "key": change.entries[0].key})
            return
    finally:
        await store.aclose()


async def host_demo(root: Path, mode: str) -> None:
    from tether.cli.demo import open_demo
    from tether.types.history import HistoryRecord

    async with open_demo(root, sqlite=True) as (host, actor, _tool):
        client = host.client(actor)
        history = host._service.history
        if mode == "first":
            created = await client.create(title="from-first")
            ref = await history.put(
                actor=actor,
                session_id=created.id,
                key="msg-1",
                record=HistoryRecord(kind="summary", summary="hello-from-first"),
            )
            emit({"event": "ready", "session_id": created.id, "ref": ref.model_dump(mode="json")})
            await read_command()
        else:
            command = await read_command()
            from tether.types.execution import HistoryRef

            ref = HistoryRef.model_validate(command["ref"])
            loaded = await history.read([ref], actor=actor)
            created = await client.create(title="from-second")
            ref2 = await history.put(
                actor=actor,
                session_id=created.id,
                key="msg-2",
                record=HistoryRecord(kind="summary", summary="hello-from-second"),
            )
            emit(
                {
                    "event": "shared",
                    "read_status": loaded[0].status,
                    "read_text": loaded[0].record.summary if loaded[0].record else None,
                    "second_id": created.id,
                    "ref2_key": ref2.key,
                }
            )


async def run(path: Path, session_id: str, role: str) -> None:
    if role == "open":
        await open_file(path)
    elif role == "lease":
        await compete(path, session_id)
    elif role == "writer":
        await write_until_killed(path, session_id)
    elif role == "follow":
        await follow(path, session_id)
    elif role in {"host-first", "host-second"}:
        await host_demo(path, role.removeprefix("host-"))
    else:
        raise RuntimeError("sqlite_child_role")


def main() -> None:
    path, session_id, role = sys.argv[1:]
    asyncio.run(run(Path(path), session_id, role))


if __name__ == "__main__":
    main()
