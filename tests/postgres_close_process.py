"""Fabricated first process: closes its client while its write ignores cancellation."""

import asyncio
import json
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

from psycopg import AsyncConnection
from test_gated_execution import DemoTool, final, proposal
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


class Stubborn(DemoTool):
    def __init__(self, target):
        super().__init__()
        self.target = target
        self.entered, self.release = asyncio.Event(), asyncio.Event()

    async def run(self, ctx, args):
        self.entered.set()
        try:
            await self.release.wait()
        except asyncio.CancelledError:
            await self.release.wait()
        await asyncio.to_thread(self.target.write_text, ctx.invocation_id)
        return "done"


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
        tool = Stubborn(Path(config["target"]))
        first = build(harness, tool=tool, model=ScriptedModel([proposal(), final()]))
        limits = ClientLimits.model_validate(config["client_limits"])
        app = Tether(
            engine=first.engine,
            store=PostgresSessionStore(root, maintenance=actor),
            history=harness.provider,
            limits=limits.model_copy(update={"shutdown_timeout_seconds": 0.05}),
        )
        await app.__aenter__()
        client = app.client(actor)
        session = await client.create(spec=first.spec.id, settings={"approval": "auto"})
        await client.send(session.id, "Fabricated input")
        await tool.entered.wait()
        emit({"event": "closed", "session": session.id, "drained": await app.aclose()})
        await asyncio.to_thread(sys.stdin.readline)
        tool.release.set()
        emit({"event": "finished", "drained": await app.wait_closed()})
    finally:
        await root.aclose()


if __name__ == "__main__":
    asyncio.run(run(json.loads(sys.stdin.readline())))
