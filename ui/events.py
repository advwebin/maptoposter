"""Server-sent events: one bus, many short-lived subscribers."""

import json
import queue
import threading
from collections import deque
from typing import Iterator

_SENTINEL = object()

# An SSE comment. It carries no event, so no client handler ever sees it -- its
# only job is to be a write that fails once the browser is gone.
_KEEPALIVE = ": keep-alive\n\n"

# How long a stream may sit in queue.get() before it must come up for air. See
# EventBus.stream for why an idle stream that never wakes is a thread leak.
HEARTBEAT_S = 15.0


def format_sse(event: str, payload: dict) -> str:
    """
    One SSE frame. Named events, JSON data, blank line terminator.

    `default=str` because a newline or an unencodable object in `data` does not
    fail politely: the frame is delimited by blank lines, and one TypeError here
    raises inside the streaming response, killing every open stream and taking
    the poisoned payload into the replay buffer where it kills the next one too.
    """
    return f"event: {event}\ndata: {json.dumps(payload, default=str)}\n\n"


class EventBus:
    """
    Fan-out of pipeline events to every open /api/events stream.

    Keeps a short replay buffer so a browser that reconnects mid-job -- or a test
    that subscribes after the fact -- still sees what happened. Publishers are
    the OSM fetch pool's worker threads, so publish() is lock-guarded.

    The lock covers the history and the subscriber list only; the puts happen
    outside it, against unbounded queues, so a slow reader can never stall a
    fetch worker mid-download.
    """

    def __init__(self, replay: int = 64) -> None:
        self._lock = threading.Lock()
        self._history: deque[tuple[str, dict]] = deque(maxlen=replay)
        self._subscribers: list[queue.Queue] = []
        self._closed = False

    def publish(self, event: str, payload: dict) -> None:
        with self._lock:
            if self._closed:
                return
            item = (event, payload)
            self._history.append(item)
            subscribers = list(self._subscribers)
        for sub in subscribers:
            sub.put(item)

    def history(self) -> list[tuple[str, dict]]:
        with self._lock:
            return list(self._history)

    def stream(self, heartbeat: float = HEARTBEAT_S) -> Iterator[str]:
        """
        Yield SSE frames: the replay buffer first, then live events.

        The heartbeat is not decoration. Starlette iterates a sync generator on
        a threadpool worker and does not interrupt it, so a stream parked
        forever in `get()` holds that worker after the tab closes -- and it is
        the same pool every `def` endpoint runs in. Waking on a timer is what
        lets the disconnect land and the generator be closed.
        """
        sub: queue.Queue = queue.Queue()
        with self._lock:
            backlog = list(self._history)
            closed = self._closed
            if not closed:
                self._subscribers.append(sub)
        try:
            for event, payload in backlog:
                yield format_sse(event, payload)
            if closed:
                return
            while True:
                try:
                    item = sub.get(timeout=heartbeat)
                except queue.Empty:
                    yield _KEEPALIVE
                    continue
                if item is _SENTINEL:
                    return
                event, payload = item
                yield format_sse(event, payload)
        finally:
            with self._lock:
                if sub in self._subscribers:
                    self._subscribers.remove(sub)

    def close(self) -> None:
        """End every open stream. New subscribers get the history and stop."""
        with self._lock:
            self._closed = True
            subscribers = list(self._subscribers)
        for sub in subscribers:
            sub.put(_SENTINEL)
