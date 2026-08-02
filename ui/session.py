"""The single in-memory session. One process, one user, one poster in progress."""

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

    Deliberately not thread-safe as a whole: mutation happens on the request
    thread, and the load and render workers only ever read a snapshot.
    """

    def __init__(self) -> None:
        self.settings: Settings = Settings.from_payload({})
        self.resolved: Resolved = resolve_settings(self.settings)
        self.data: FetchedData | None = None
        self.loaded: LoadedMap | None = None
        self.fonts: dict | None = None
        self.logo = None

    def apply_settings(self, payload: dict) -> dict:
        self.settings = Settings.from_payload(payload)
        self.resolved = resolve_settings(self.settings)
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
        self.loaded = LoadedMap(key=place_key(self.settings),
                                radius=fetch_radius(self.settings, self.resolved.size),
                                label=label, edge_count=edge_count,
                                partial_layers=tuple(partial))


def get_session(app) -> StudioSession:
    """The app's one session, created on first use."""
    if not hasattr(app.state, "session"):
        app.state.session = StudioSession()
    return app.state.session
