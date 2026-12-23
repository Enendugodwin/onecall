"""In-process pub/sub hub used to push live events to dashboards over WebSocket.

Single-process only (the MVP runs one uvicorn worker). Frontends also poll the
REST API periodically, so a missed event is never fatal.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from typing import Any

logger = logging.getLogger("onecall.events")

MAX_QUEUE = 200


class EventHub:
    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue] = set()
        self._lock = threading.Lock()

    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=MAX_QUEUE)
        with self._lock:
            self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        with self._lock:
            self._subscribers.discard(queue)

    @property
    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._subscribers)

    def publish(self, event: dict[str, Any]) -> None:
        """Publish an event from any thread / event loop."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        with self._lock:
            subscribers = list(self._subscribers)
        for queue in subscribers:
            if loop is not None:
                self._put(queue, event, loop)
            else:
                # Called from a worker thread: hop back to the queue's loop.
                queue_loop = getattr(queue, "_onecall_loop", None)
                if queue_loop is not None and not queue_loop.is_closed():
                    queue_loop.call_soon_threadsafe(self._put_nowait, queue, event)

    def bind_loop(self, queue: asyncio.Queue) -> None:
        try:
            setattr(queue, "_onecall_loop", asyncio.get_running_loop())
        except RuntimeError:  # pragma: no cover
            pass

    def _put(self, queue: asyncio.Queue, event: dict[str, Any], loop: asyncio.AbstractEventLoop) -> None:
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            self._put_nowait(queue, event)
        else:
            loop.call_soon_threadsafe(self._put_nowait, queue, event)

    @staticmethod
    def _put_nowait(queue: asyncio.Queue, event: dict[str, Any]) -> None:
        try:
            queue.put_nowait(event)
        except asyncio.QueueFull:
            # Drop the oldest event to keep the live stream moving.
            try:
                queue.get_nowait()
                queue.put_nowait(event)
            except Exception:  # pragma: no cover
                pass
