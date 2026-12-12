"""Read-only evidence a tool may supply for one unknown invocation."""

from pydantic import Field

from tether.types import Payload
from tether.types.execution import ToolOutput


class Completed(Payload):
    invocation_id: str = Field(min_length=1)
    output: ToolOutput | str


class NotCompleted(Payload):
    invocation_id: str = Field(min_length=1)


class Unknown(Payload):
    invocation_id: str | None = None
