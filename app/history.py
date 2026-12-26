"""In-memory calculation history: the last 20 successful calculations.

A ``deque(maxlen=20)`` evicts the oldest entry automatically when full.
A lock serialises appends so concurrent requests cannot interleave.
Nothing is persisted: restarting the process clears the history.
"""

from __future__ import annotations

import threading
from collections import deque
from datetime import datetime, timezone
from typing import Any

MAX_HISTORY = 20


class HistoryStore:
    """Thread-safe, capped, in-memory history (newest first when read)."""

    def __init__(self, maxlen: int = MAX_HISTORY) -> None:
        self._entries: deque[dict[str, Any]] = deque(maxlen=maxlen)
        self._lock = threading.Lock()

    def record(self, entry: dict[str, Any]) -> None:
        """Append ``entry``, stamping it with the current UTC time."""
        stamped = {"timestamp": datetime.now(timezone.utc).isoformat(), **entry}
        with self._lock:
            self._entries.append(stamped)

    def all(self) -> list[dict[str, Any]]:
        """Return all entries, most recent first."""
        with self._lock:
            return list(reversed(self._entries))

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()


# Shared instance used by the API routes.
history_store = HistoryStore()
