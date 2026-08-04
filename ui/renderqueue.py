"""One render at a time. Newest wins for previews; exports are never dropped."""

import threading
from collections import deque
from typing import Callable


class RenderJob:
    """A unit of matplotlib work and its outcome."""

    def __init__(self, fn: Callable[[], object]) -> None:
        self._fn = fn
        self.result: object | None = None
        self.error: BaseException | None = None
        self.dropped = False
        self._settled = threading.Event()

    def run(self) -> None:
        try:
            self.result = self._fn()
        except BaseException as exc:            # reported, not swallowed
            self.error = exc
        finally:
            # The worker must survive anything a render throws, and a caller
            # parked in wait() must be released by every path out of here --
            # including KeyboardInterrupt, which is why this is BaseException.
            self._settled.set()

    def drop(self) -> None:
        self.dropped = True
        self._settled.set()

    def wait(self, timeout: float | None = None) -> bool:
        return self._settled.wait(timeout)


class RenderQueue:
    """
    Serialises every figure through one worker thread.

    render.py drives global pyplot state, which is not thread-safe, so this is a
    correctness requirement rather than a throttle. Droppable jobs (previews)
    keep only the newest pending request -- a superseded preview is never run,
    which is what stops a slider drag queuing forty renders. Non-droppable jobs
    (exports) queue in order and always run.
    """

    def __init__(self) -> None:
        self._condition = threading.Condition()
        self._pending: RenderJob | None = None
        self._queue: deque[RenderJob] = deque()
        self._closed = False
        self._thread = threading.Thread(target=self._run, daemon=True, name="render")
        self._thread.start()

    @property
    def worker_ident(self) -> int | None:
        """
        The worker thread's id.

        Exposed so the code that touches pyplot can prove it is running here
        rather than trusting that it was submitted correctly -- the whole
        thread-safety argument rests on that being true.
        """
        return self._thread.ident

    def submit(self, fn: Callable[[], object], *, droppable: bool = False) -> RenderJob:
        job = RenderJob(fn)
        with self._condition:
            if self._closed:
                # Settled, never run: a caller blocked on wait() after shutdown
                # would otherwise hang until the process died.
                job.drop()
                return job
            if droppable:
                if self._pending is not None:
                    self._pending.drop()
                self._pending = job
            else:
                self._queue.append(job)
            self._condition.notify()
        return job

    def _next(self) -> RenderJob | None:
        """The next job to run, or None once the queue has closed."""
        with self._condition:
            while not self._closed and not self._queue and self._pending is None:
                self._condition.wait()
            if self._closed:
                return None
            # Exports first: a preview that arrives mid-export is worth less
            # than the file the user asked for, and it will be superseded by
            # the next one anyway.
            if self._queue:
                return self._queue.popleft()
            job, self._pending = self._pending, None
            return job

    def _run(self) -> None:
        while True:
            job = self._next()
            if job is None:
                return
            job.run()

    def close(self) -> None:
        """Stop the worker and settle everything still waiting. Idempotent."""
        with self._condition:
            self._closed = True
            for job in self._queue:
                job.drop()
            self._queue.clear()
            if self._pending is not None:
                self._pending.drop()
                self._pending = None
            self._condition.notify_all()
