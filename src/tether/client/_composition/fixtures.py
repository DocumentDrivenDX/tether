from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from .host import ProvidedStorage


@asynccontextmanager
async def fabricated_storage() -> AsyncGenerator[ProvidedStorage]:
    from tether.history.jsonl import JsonlHistory
    from tether.stores.jsonl import JsonlSessionStore
    from tether.stores.memory import MemoryFiles

    files = MemoryFiles()
    store = await JsonlSessionStore.open(files)
    try:
        history = await JsonlHistory.open(files)
        yield ProvidedStorage(store=store, history=history)
    finally:
        await store.aclose()
