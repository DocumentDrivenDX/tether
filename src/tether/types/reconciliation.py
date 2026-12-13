"""Read-only evidence a tool may supply for one unknown invocation."""

from pydantic import Field

from tether.types import Payload
from tether.types.execution import ToolOutput


class Completed(Payload):
    invocation_id: str = Field(min_length=1)
    output: ToolOutput | str


class NotCompleted(Payload):
    """The target shows that the action did not happen and can no longer happen late.

    The original call may still be running in another process, which Tether cannot see.
    "Not found yet" is therefore ``Unknown``: settling early lets the action run twice.
    """

    invocation_id: str = Field(min_length=1)


class Unknown(Payload):
    invocation_id: str | None = None
