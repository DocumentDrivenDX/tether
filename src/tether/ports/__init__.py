from collections.abc import AsyncIterator
from typing import Protocol

from tether.types import AttemptRecorder as AttemptRecorder
from tether.types import Credential as Credential
from tether.types import ModelRequest, StreamItem
from tether.types.execution import Bound as Bound
from tether.types.execution import MessageHistory as MessageHistory
from tether.types.execution import NeedsInput as NeedsInput
from tether.types.execution import Policy as Policy
from tether.types.execution import Provider as Provider
from tether.types.execution import ResultGuard as ResultGuard
from tether.types.execution import ScopeBinder as ScopeBinder
from tether.types.execution import SpecResolver as SpecResolver
from tether.types.execution import Tool as Tool
from tether.types.execution import TurnLog as TurnLog
from tether.types.history import HistoryProvider as HistoryProvider
from tether.types.storage import JournalFiles as JournalFiles
from tether.types.storage import SessionStore as SessionStore
from tether.types.telemetry import AuditSink as AuditSink
from tether.types.telemetry import SelectiveAuditSink as SelectiveAuditSink
from tether.types.telemetry import Span as Span
from tether.types.telemetry import Tracer as Tracer


class ModelPort(Protocol):
    provider: str

    def stream(self, request: ModelRequest) -> AsyncIterator[StreamItem]: ...
