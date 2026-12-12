"""One owned loop for interval recovery and opt-in automatic resume."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextvars import Context
from datetime import datetime
from typing import Protocol, runtime_checkable

from tether.types.client import ReadLimit
from tether.types.execution import Actor, Clock
from tether.types.storage import RecoveredTurn, SessionStore, Unsupported

from .turns import OwnedTurns, observe

ResumeActor = Callable[[str], Awaitable[Actor | None]]

_log = logging.getLogger(__name__)

Cursor = tuple[bytes, bytes]  # Opaque to the service: the store's last handled key.


@runtime_checkable
class BatchRecovery(Protocol):
    """A store that can recover a shared backlog in small passes that skip busy sessions."""

    async def recover_batch(
        self, *, now: datetime, after: Cursor | None, limit: int
    ) -> tuple[tuple[RecoveredTurn, ...], Cursor | None]: ...


def check_recovery(resume: str, interval: float | None) -> None:
    if interval is not None and not 0 < interval < float("inf"):
        raise ValueError("invalid_recover_interval")
    if resume == "auto" and interval is None:
        # A restart inside the lease window would otherwise never resume.
        raise Unsupported("auto_resume_requires_recover_interval")


class Recovering:
    """Resume only the turns that this service's own recovery closed, one acceptance at a time."""

    def __init__(
        self,
        *,
        store: SessionStore,
        turns: OwnedTurns,
        clock: Clock,
        interval: float | None,
        resume_actor: ResumeActor | None,
        actor_timeout: float,
    ) -> None:
        self.store, self.turns, self.clock = store, turns, clock
        self.interval, self.resume_actor = interval, resume_actor
        self.actor_timeout = actor_timeout
        self.queue: asyncio.Queue[RecoveredTurn] = asyncio.Queue()
        self._cursor: Cursor | None = None
        self._stopped = False
        self._pass: asyncio.Task[tuple[RecoveredTurn, ...]] | None = None
        self._loop: asyncio.Task[None] | None = None
        self._abandoned: set[asyncio.Task[Actor | None]] = set()

    async def open(self) -> tuple[RecoveredTurn, ...]:
        found = await self._recover()
        # Without identities there is nothing to pace, so open finishes the whole backlog.
        while self.resume_actor is None and self._cursor is not None and not self._stopped:
            found += await self._recover()
        if self._stopped:
            return ()
        if self.interval is not None:
            self._loop = asyncio.create_task(self._run(self.interval), context=Context())
        return found

    def stop(self) -> None:
        """Cancel the loop; an in-flight recovery pass still commits before wait returns."""
        self._stopped = True
        for task in (self._loop, *self._abandoned):
            if task is not None:
                task.cancel()

    async def wait(self) -> None:
        while running := {
            task for task in (self._pass, self._loop, *self._abandoned) if task and not task.done()
        }:
            await asyncio.wait(running)

    async def _recover(self) -> tuple[RecoveredTurn, ...]:
        self._pass = asyncio.create_task(self._commit_pass(), context=Context())
        self._pass.add_done_callback(observe)
        return await asyncio.shield(self._pass)

    async def _commit_pass(self) -> tuple[RecoveredTurn, ...]:
        if isinstance(self.store, BatchRecovery):
            found, self._cursor = await self.store.recover_batch(
                now=self.clock(),
                after=self._cursor,
                limit=self.turns.access.limits.max_active_turns,
            )
        else:
            found = await self.store.recover(now=self.clock())
        if self.resume_actor is not None:
            for turn in found:
                self.queue.put_nowait(turn)
        return found

    async def _run(self, interval: float) -> None:
        failed = False
        while True:
            # The next pass waits for this queue, so a backlog is closed only as fast as it resumes.
            while self.resume_actor is not None and not self.queue.empty():
                turn = self.queue.get_nowait()
                try:
                    await self._resume(self.resume_actor, turn)
                finally:
                    self.queue.task_done()
            if failed or self._cursor is None:
                await asyncio.sleep(interval)
            try:
                await self._recover()
                failed = False
            except Exception as error:
                failed = True
                _log.warning("recovery_failed error=%s", type(error).__name__)

    async def _free_slot(self) -> None:
        while len(self.turns.jobs) >= self.turns.access.limits.max_active_turns:
            running = [job.task for job in self.turns.jobs.values() if job.task is not None]
            await asyncio.wait(running, return_when=asyncio.FIRST_COMPLETED)

    async def _identify(self, identify: ResumeActor, session_id: str) -> Actor | None:
        """Run application code in its own task, so it can neither stop the loop nor act late."""
        while len(self._abandoned) >= self.turns.access.limits.max_active_turns:
            await asyncio.wait(self._abandoned, return_when=asyncio.FIRST_COMPLETED)

        async def ask() -> Actor | None:
            return await identify(session_id)

        task = asyncio.create_task(ask(), context=Context())
        try:
            done, _ = await asyncio.wait((task,), timeout=self.actor_timeout)
        finally:
            if not task.done():
                task.cancel()
                self._abandoned.add(task)
                task.add_done_callback(self._abandoned.discard)
                task.add_done_callback(observe)
        if not done:
            raise TimeoutError
        return task.result()

    async def _resume(self, identify: ResumeActor, turn: RecoveredTurn) -> None:
        sid = turn.session_id
        if not turn.resumable:
            _log.warning("auto_resume_declined session=%s reason=not_resumable", sid)
            return
        try:
            while True:
                # Ask for the identity only once a turn can start, so its credential is current.
                await self._free_slot()
                actor = await self._identify(identify, sid)
                if actor is None:
                    _log.warning("auto_resume_declined session=%s reason=no_actor", sid)
                    return
                try:
                    await self.turns.resume(actor, sid, interrupted=turn.turn_id, automatic=True)
                    return
                except ReadLimit as error:
                    if error.args != ("active_turn_limit",):
                        raise
        except asyncio.CancelledError:
            task = asyncio.current_task()
            if task is None or task.cancelling():
                raise
            self._refused(sid, "CancelledError")
        except Exception as error:
            self._refused(sid, type(error).__name__)

    @staticmethod
    def _refused(session_id: str, error: str) -> None:
        _log.warning("auto_resume_refused session=%s error=%s", session_id, error)
