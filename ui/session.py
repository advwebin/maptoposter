"""The single in-memory session. One process, one user, one poster in progress."""

import threading
from dataclasses import dataclass, field

from render import FetchedData
from ui.settings import (
    Resolved,
    Settings,
    fetch_radius,
    place_key,
    resolve_settings,
    settings_response,
)


@dataclass
class LoadedMap:
    """What the last successful OSM job produced."""

    key: tuple
    radius: int
    label: str
    edge_count: int = 0
    partial_layers: tuple = field(default_factory=tuple)


class StudioSession:
    """
    Settings, fetched data, logo and progress plumbing for one browser tab.

    `settings` and `resolved` are two halves of one value, so every write to the
    pair and every read that spans it happens under `lock`. This is not
    paranoia about a single user: FastAPI runs `def` endpoints in a threadpool,
    so two POSTs from one debounced panel really do land on two threads, and an
    interleaved write pairs one request's Settings with another's Resolved. The
    load and render workers of Task 9 take the same lock.

    It is an RLock so a caller may hold it across several session calls without
    deadlocking on the ones that lock internally.
    """

    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.settings: Settings = Settings.from_payload({})
        self.resolved: Resolved = resolve_settings(self.settings)
        self.data: FetchedData | None = None
        self.loaded: LoadedMap | None = None
        self.fonts: dict | None = None
        self.logo = None

    def apply_settings(self, payload: dict) -> dict:
        # resolve_settings is pure and the expensive half, so do it before the
        # lock; only the swap and the read of the pair need to be atomic.
        settings = Settings.from_payload(payload)
        resolved = resolve_settings(settings)
        with self.lock:
            self.settings = settings
            self.resolved = resolved
            return settings_response(self)

    def needs_fetch(self) -> bool:
        """§9.2: staleness is server truth; the client never guesses."""
        if self.loaded is None:
            return True
        if place_key(self.settings) != self.loaded.key:
            return True
        return fetch_radius(self.settings, self.resolved.size) > self.loaded.radius

    def is_loading(self) -> bool:
        return False        # replaced in Task 9

    def loaded_summary(self) -> dict | None:
        if self.loaded is None:
            return None
        return {"label": self.loaded.label, "edge_count": self.loaded.edge_count,
                "partial_layers": list(self.loaded.partial_layers),
                "distance": self.loaded.key[3]}

    def mark_loaded(self, label: str, edge_count: int = 0, partial=()) -> None:
        """Record a completed job. Tests use it directly to skip the network."""
        with self.lock:
            self.loaded = LoadedMap(
                key=place_key(self.settings),
                radius=fetch_radius(self.settings, self.resolved.size),
                label=label, edge_count=edge_count,
                partial_layers=tuple(partial))


_CREATE_LOCK = threading.Lock()


def get_session(app) -> StudioSession:
    """The app's one session, created on first use -- once, under any race."""
    with _CREATE_LOCK:
        if not hasattr(app.state, "session"):
            app.state.session = StudioSession()
        return app.state.session
