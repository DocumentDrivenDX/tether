"""Optional SQLite live store. Several processes on one computer can share one file.

A network file system is not supported. `synchronous=FULL` is the default and declares
`durability=os`; `NORMAL` declares `durability=process`.
"""

from .store import SqliteStore as SqliteStore

__all__ = ["SqliteStore"]
