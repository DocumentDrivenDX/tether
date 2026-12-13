"""Multi-process JSONL history with per-operation POSIX file locks."""

from __future__ import annotations

import asyncio
import fcntl
import os
from collections.abc import Callable, Generator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import TypeVar, cast

from tether.types.canonical import canonical, digest
from tether.types.execution import Actor, CommitUnknown, EntryConflict, HistoryRef
from tether.types.history import (
    ExchangeBinding,
    ExchangeRefs,
    HistoryCapabilities,
    HistoryRecord,
    HistoryValue,
    StoredHistory,
)
from tether.types.history_codec import exchange_source, verify_exchange
from tether.types.lifetime import settle_completion
from tether.types.storage import FileHead, IntegrityError, StorageLimits, StoreError

from .files import decode, encode, inspect_file, load_head, make_directory, save_head

CODEC = "tether-history-v1"
T = TypeVar("T")


class SharedJsonlHistory:
    """Append-only JSONL history shared across processes on one local filesystem."""

    id = "jsonl"

    def __init__(self, path: Path, limits: StorageLimits) -> None:
        self._loop = asyncio.get_running_loop()
        self.path = path
        self.limits = limits.model_copy(deep=True)
        self.capabilities = HistoryCapabilities(
            writable=True,
            externally_recorded=False,
            durability="os",
            delivery="immediate",
            coverage=frozenset({"message", "model_exchange", "summary"}),
        )
        self._executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="tether-jsonl-history"
        )
        self._active: set[asyncio.Future[object]] = set()
        self._index: dict[tuple[str, str, str], tuple[HistoryRef, int]] = {}
        self._index_bytes = 0
        self._head = FileHead(end=0, sha256=None)
        self._closed = False
        self._drained = False
        self._poisoned = False

    @classmethod
    async def open(
        cls, path: str | Path, *, limits: StorageLimits | None = None
    ) -> SharedJsonlHistory:
        history = cls(Path(path), limits or StorageLimits())
        try:
            await history._io(history._initialize)
        except BaseException:
            await history.aclose()
            raise
        return history

    def _history_path(self) -> Path:
        return self.path / "history.jsonl"

    def _head_path(self) -> Path:
        return self.path / "history.head"

    @contextmanager
    def _locked(self) -> Generator[None, None, None]:
        make_directory(self.path)
        descriptor = os.open(self.path / "history.lock", os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(descriptor, fcntl.LOCK_UN)
        finally:
            os.close(descriptor)

    def _initialize(self) -> None:
        with self._locked():
            file_path = self._history_path()
            head, _ = inspect_file(
                file_path, self.limits.max_batch_bytes, self.limits.max_startup_batches
            )
            head_path = self._head_path()
            if not head_path.exists() or load_head(head_path) != head:
                save_head(head_path, head)
            self._scan_from(0, None, head.end)
            self._head = head

    def _sync(self) -> None:
        file_path = self._history_path()
        head, _ = inspect_file(
            file_path, self.limits.max_batch_bytes, self.limits.max_startup_batches
        )
        head_path = self._head_path()
        if not head_path.exists() or load_head(head_path) != head:
            save_head(head_path, head)
        if head.end < self._head.end:
            raise IntegrityError("history_truncated")
        if head.end == self._head.end:
            if head.sha256 != self._head.sha256:
                raise IntegrityError("history_integrity")
            return
        self._scan_from(self._head.end, self._head.sha256, head.end)
        self._head = head

    def _scan_from(self, start: int, previous: str | None, end: int) -> None:
        file_path = self._history_path()
        offset = start
        with file_path.open("rb") as source:
            source.seek(start)
            while offset < end:
                line = source.readline(self.limits.max_batch_bytes + 1)
                if not line or not line.endswith(b"\n"):
                    raise IntegrityError("history_integrity")
                batch = decode(line)
                if batch.previous != previous:
                    raise IntegrityError("batch_chain_invalid")
                try:
                    stored = StoredHistory.model_validate(batch.payload)
                    self._verify(stored)
                except ValueError:
                    raise IntegrityError("history_integrity") from None
                key = (stored.ref.owner, stored.ref.session_id, stored.ref.key)
                if key in self._index:
                    raise IntegrityError("duplicate_history_key")
                self._account(stored.ref)
                self._index[key] = (stored.ref, offset)
                offset += len(line)
                previous = batch.sha256

    def _account(self, ref: HistoryRef, *, commit: bool = True) -> None:
        size = len(canonical(ref.model_dump(mode="json")))
        if self._index_bytes + size > self.limits.max_index_bytes:
            raise StoreError("history_index_limit")
        if commit:
            self._index_bytes += size

    @staticmethod
    def _verify(stored: StoredHistory) -> None:
        if (
            stored.ref.codec != CODEC
            or stored.ref.provider != "jsonl"
            or stored.ref.kind != stored.record.kind
            or stored.ref.component != "record"
            or stored.ref.sha256 != digest(stored.record.model_dump(mode="json"))
        ):
            raise IntegrityError("history_integrity")

    def _check_loop(self) -> None:
        if asyncio.get_running_loop() is not self._loop:
            raise RuntimeError("wrong_event_loop")

    async def _io(self, function: Callable[..., T], *args: object) -> T:
        self._check_loop()
        if self._closed or self._poisoned:
            raise StoreError("history_unavailable")
        if len(self._active) >= self.limits.max_pending_io:
            raise StoreError("io_capacity")
        future = self._loop.run_in_executor(self._executor, function, *args)
        tracked = cast(asyncio.Future[object], future)
        self._active.add(tracked)
        tracked.add_done_callback(self._finished)
        async with asyncio.timeout(self.limits.io_seconds):
            return await asyncio.shield(future)

    def _finished(self, future: asyncio.Future[object]) -> None:
        self._active.discard(future)
        if not future.cancelled():
            future.exception()

    def _put_sync(self, ref: HistoryRef, stored: StoredHistory) -> HistoryRef:
        address = (ref.owner, ref.session_id, ref.key)
        with self._locked():
            self._sync()
            if address in self._index:
                existing, _ = self._index[address]
                if existing != ref:
                    raise EntryConflict("history_conflict")
                return ref
            self._account(ref, commit=False)
            line = encode(stored.model_dump(mode="json"), self._head.sha256)
            if len(line) > self.limits.max_batch_bytes:
                raise StoreError("batch_too_large")
            file_path = self._history_path()
            offset = self._head.end
            try:
                with file_path.open("r+b") as output:
                    output.seek(0, os.SEEK_END)
                    if output.tell() != offset:
                        raise IntegrityError("journal_changed_outside_writer")
                    output.write(line)
                    output.flush()
                    os.fsync(output.fileno())
                updated = FileHead(end=offset + len(line), sha256=decode(line).sha256)
                save_head(self._head_path(), updated)
                self._head = updated
            except OSError:
                self._poisoned = True
                raise CommitUnknown("history_commit_unknown") from None
            self._account(ref)
            self._index[address] = (ref, offset)
            return ref

    async def put(
        self, *, actor: Actor, session_id: str, key: str, record: HistoryRecord
    ) -> HistoryRef:
        record = HistoryRecord.model_validate(record.model_dump(mode="json"))
        ref = HistoryRef(
            provider=self.id,
            key=key,
            owner=actor.id,
            session_id=session_id,
            codec=CODEC,
            kind=record.kind,
            sha256=digest(record.model_dump(mode="json")),
        )
        stored = StoredHistory(ref=ref, record=record)
        try:
            result, cancelled = await settle_completion(self._io(self._put_sync, ref, stored))
        except TimeoutError:
            self._poisoned = True
            raise CommitUnknown("history_commit_unknown") from None
        if cancelled:
            raise asyncio.CancelledError
        return result

    def _read_sync(self, ref: HistoryRef, actor_id: str) -> HistoryValue:
        if actor_id != ref.owner:
            return HistoryValue(ref=ref, status="denied", reason="denied")
        if ref.codec != CODEC or ref.provider != self.id or ref.component != "record":
            return HistoryValue(ref=ref, status="unsupported", reason="unsupported_history_codec")
        address = (actor_id, ref.session_id, ref.key)
        indexed = self._index.get(address)
        if indexed is None:
            with self._locked():
                self._sync()
            indexed = self._index.get(address)
        if indexed is None:
            return HistoryValue(ref=ref, status="missing", reason="history_missing")
        expected, offset = indexed
        if expected != ref:
            return HistoryValue(ref=ref, status="integrity_error", reason="history_integrity")
        return self._load_record(ref, offset)

    def _load_record(self, ref: HistoryRef, offset: int) -> HistoryValue:
        try:
            with self._history_path().open("rb") as source:
                source.seek(offset)
                line = source.readline(self.limits.max_batch_bytes + 1)
                if not line or not line.endswith(b"\n"):
                    raise IntegrityError("batch_integrity")
                stored = StoredHistory.model_validate(decode(line).payload)
                self._verify(stored)
                if stored.ref != ref:
                    raise IntegrityError("history_integrity")
        except (ValueError, IntegrityError):
            return HistoryValue(ref=ref, status="integrity_error", reason="history_integrity")
        except (OSError, StoreError):
            return HistoryValue(ref=ref, status="unavailable", reason="history_unavailable")
        return HistoryValue(ref=ref, status="ready", record=stored.record)

    async def read(self, refs: Sequence[HistoryRef], *, actor: Actor) -> tuple[HistoryValue, ...]:
        self._check_loop()
        if len(refs) > self.limits.page_limit:
            raise StoreError("history_read_limit")
        return tuple([await self._io(self._read_sync, ref, actor.id) for ref in refs])

    def _lookup_exchange_sync(self, actor_id: str, session_id: str, key: str) -> HistoryRef | None:
        address = (actor_id, session_id, key)
        indexed = self._index.get(address)
        if indexed is None:
            with self._locked():
                self._sync()
            indexed = self._index.get(address)
        return indexed[0] if indexed is not None else None

    async def bind_exchange(self, *, actor: Actor, binding: ExchangeBinding) -> ExchangeRefs:
        if actor.id != binding.owner or binding.codec != "model-port-v1":
            raise StoreError("unsupported_exchange_binding")
        key = f"attempt:{binding.identity.attempt_id}:{binding.codec}:{binding.exchange_sha256}"
        ref = await self._io(self._lookup_exchange_sync, actor.id, binding.identity.session_id, key)
        if ref is None:
            raise StoreError("exchange_not_observed")
        value = await self._io(self._read_sync, ref, actor.id)
        record = value.record
        if record is None or ref.sha256 != binding.exchange_sha256:
            raise IntegrityError("exchange_integrity")
        verify_exchange(binding, record)
        source = exchange_source(binding, record)
        source_ref = (
            None
            if source is None
            else await self.put(
                actor=actor,
                session_id=binding.identity.session_id,
                key=f"source:{binding.identity.attempt_id}:{binding.source_sha256}",
                record=source,
            )
        )
        return ExchangeRefs(exchange=ref, source=source_ref)

    async def aclose(self) -> bool:
        self._check_loop()
        if self._closed and self._drained:
            return True
        self._closed = True
        if self._active:
            _, pending = await asyncio.wait(set(self._active), timeout=self.limits.shutdown_seconds)
            if pending:
                return False
        await asyncio.to_thread(self._executor.shutdown, wait=True)
        self._drained = True
        return True
