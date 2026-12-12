"""Fabricated peer process that opens one client with automatic resume on a shared database."""

import asyncio
import json
import sys
from contextlib import asynccontextmanager
from types import SimpleNamespace

from psycopg import AsyncConnection
from test_gated_execution import final
from test_resume_engine import build

from tether import Tether
from tether.models.testing import ScriptedModel
from tether.stores.postgres import DatabaseRoot, PostgresHistory
from tether.stores.postgres.store import PostgresSessionStore
from tether.types import ModelExecutionLimits
from tether.types.client import ClientLimits
from tether.types.execution import Actor


def emit(value):
    print(json.dumps(value), flush=True)


async def run(config):
    actor = Actor(id=config["owner"])

    @asynccontextmanager
    async def source(caller, session_id):
        async with await AsyncConnection.connect(config["connection"]) as connection:
            yield connection

    root = await DatabaseRoot.open(source, actor=actor, schema=config["schema"])
    try:
        harness = SimpleNamespace(
            provider=PostgresHistory(root),
            limits=ModelExecutionLimits.model_validate(config["limits"]),
            engines=[],
        )
        peer = build(harness, safe=True, model=ScriptedModel([final()]))

        async def identify(session_id):
            return actor

        emit({"event": "ready"})
        await asyncio.to_thread(sys.stdin.readline)
        async with Tether(
            engine=peer.engine,
            store=PostgresSessionStore(root, maintenance=actor),
            history=harness.provider,
            limits=ClientLimits.model_validate(config["client_limits"]),
            resume="auto",
            resume_actor=identify,
            recover_interval=0.05,
        ) as app:
            # Startup recovery queued whatever this process closed; the other peer queued none.
            async with asyncio.timeout(300):
                await app._recovering.queue.join()
                await app.turns.wait_closed()
            report = {
                "recovered": len(app.recovered),
                "tools": len(peer.tool.calls),
                "models": len(peer.model.requests),
            }
        assert app.drained
        emit(report)
    finally:
        await root.aclose()


if __name__ == "__main__":
    asyncio.run(run(json.loads(sys.stdin.readline())))
