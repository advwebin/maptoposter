"""The single in-memory session. One process, one user, one poster in progress."""

import threading
from dataclasses import dataclass, field

import osmnx as ox
from lat_lon_parser import parse

from osm_fetch import (
    PARK_TAGS,
    WATER_TAGS,
    classify_fetch_error,
    fetch_all,
    fetch_features,
    get_coordinates,
)
from render import FetchedData
from ui import copy
from ui.events import EventBus
from ui.settings import (
    Resolved,
    Settings,
    fetch_radius,
    place_key,
    resolve_settings,
    settings_response,
)

# Worst wins when several layers fail for different reasons: "your connection is
# down" also explains a throttle, but "wait a minute and try again" is actively
# wrong advice for a dead connection.
_ERROR_SEVERITY = {"generic": 0, "throttled": 1, "offline": 2}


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
        self.events = EventBus()
        self._job: threading.Thread | None = None
        self._layers: dict = {}
        self._job_done = threading.Event()
        self._job_done.set()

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

    def loaded_summary(self) -> dict | None:
        if self.loaded is None:
            return None
        return {"label": self.loaded.label, "edge_count": self.loaded.edge_count,
                "partial_layers": list(self.loaded.partial_layers),
                "distance": self.loaded.key[3]}

    def mark_loaded(self, label: str, edge_count: int = 0, partial=()) -> None:
        """Record a completed job. Tests use it directly to skip the network."""
        with self.lock:
            self._record_loaded(self.settings,
                                fetch_radius(self.settings, self.resolved.size),
                                label, edge_count, partial)

    def _record_loaded(self, s: Settings, radius: int, label: str,
                       edge_count: int = 0, partial=()) -> None:
        """
        Record a job against the settings it actually ran with.

        The load job reads its Settings once and then spends twenty seconds in
        Overpass, during which the panel keeps posting. Keying the result off
        `self.settings` at the end would stamp a city typed mid-fetch onto the
        download of the previous one -- `needs_fetch` would say False for a
        place that was never fetched, and the stale banner would never appear.
        """
        with self.lock:
            self.loaded = LoadedMap(key=place_key(s), radius=radius, label=label,
                                    edge_count=edge_count,
                                    partial_layers=tuple(partial))

    # -- the OSM job ------------------------------------------------------

    def publish(self, event: str, payload: dict | None = None, **extra) -> None:
        """
        Progress sink, shaped so it can be passed straight to progress.emit.

        Also snapshots fetch_layer_done payloads: the classified failure reason
        for each layer is what turns into the §4.3 message. Called from the
        fetch pool's worker threads -- EventBus.publish is locked, and the dict
        write below is a single store into a dict no one iterates until the pool
        has been joined.
        """
        data = dict(payload or {})
        data.update(extra)
        if event == "fetch_layer_done":
            self._layers[data.get("layer")] = data
        self.events.publish(event, data)

    def is_loading(self) -> bool:
        return not self._job_done.is_set()

    def wait_for_load(self, timeout: float | None = None) -> bool:
        """Block until the current job settles. Used by tests."""
        return self._job_done.wait(timeout)

    def _start(self, target) -> bool:
        """One OSM job in flight, ever -- Overpass grants two slots per IP and the
        fetch pool already uses both.

        The check and the claim are one atomic step: two clicks land on two
        threadpool threads, and a torn check here is exactly the second pair of
        slots this refuses to open.
        """
        with self.lock:
            if self.is_loading():
                return False
            self._layers = {}
            self._job_done.clear()
            try:
                self._job = threading.Thread(target=self._guard(target),
                                             daemon=True, name="osm-load")
                self._job.start()
            except RuntimeError:
                # Nothing else clears the flag if the thread never runs, and a
                # session stuck "busy" needs a server restart to recover.
                self._job_done.set()
                raise
        return True

    def _guard(self, target):
        """Wrap a job body so it always ends in exactly one terminal event."""
        def run():
            try:
                target()
            except Exception as exc:                     # never a silent hang
                kind = classify_fetch_error(exc)
                self.publish("error", {"kind": kind,
                                       **copy.formatted(copy.FETCH_ERROR_BY_KIND[kind]),
                                       "detail": str(exc)})
            finally:
                self._job_done.set()
        return run

    def start_load(self) -> bool:
        return self._start(self._run_load)

    def retry_feature_layers(self) -> bool:
        return self._start(self._run_feature_retry)

    def _layer_error_kind(self) -> str:
        """The one cause to word the failure from, worst-wins across the layers."""
        kinds = [layer.get("error") for layer in list(self._layers.values())
                 if not layer.get("ok")]
        known = [kind for kind in kinds if kind in _ERROR_SEVERITY]
        if not known:
            return "generic"
        return max(known, key=_ERROR_SEVERITY.__getitem__)

    def _publish_fetch_error(self, kind: str, detail: str | None = None) -> None:
        payload = {"kind": kind, **copy.formatted(copy.FETCH_ERROR_BY_KIND[kind])}
        if detail:
            payload["detail"] = detail
        self.publish("error", payload)

    def _resolve_point(self, s: Settings):
        if s.has_coordinates:
            point = (parse(s.latitude), parse(s.longitude))
            self.publish("geocode_start")
            self.publish("geocode_done", {"cached": True, "lat": point[0],
                                          "lon": point[1]})
            return point
        return get_coordinates(s.city, s.country, progress=self.publish)

    def _publish_geocode_error(self, s: Settings, exc: Exception) -> None:
        """
        Geocoding raises one ValueError for two very different causes.

        osm_fetch wraps *every* geocoder failure in "Could not find coordinates
        for ..." -- including an unreachable network -- and emits no terminal
        event of its own, so this is the only thing that ends the stage. Telling
        someone to check their spelling while their wifi is off sends them
        looking in the wrong place, so the cause is classified first and only an
        unclassifiable failure attaches to the country field (§4.3).
        """
        kind = classify_fetch_error(exc)
        if kind != "generic":
            self._publish_fetch_error(kind, detail=str(exc))
            return
        self.publish("error", {"kind": "geocode", "field": "country",
                               **copy.formatted(copy.GEOCODE_FAIL,
                                                query=f"{s.city}, {s.country}"),
                               "detail": str(exc)})

    def _run_load(self) -> None:
        # `settings` and `resolved` are two halves of one value, so read them as
        # a pair -- but never hold the lock across the fetch itself, or every
        # settings POST waits out the twenty seconds this job exists to hide.
        with self.lock:
            s, resolved = self.settings, self.resolved
        try:
            point = self._resolve_point(s)
        except ValueError as exc:
            self._publish_geocode_error(s, exc)
            return

        # The fetcher gets the over-fetch radius; the renderer gets the user's
        # raw distance and compensates for aspect itself (render.create_poster).
        radius = fetch_radius(s, resolved.size)
        graph, water, parks = fetch_all(point, radius, network_type=s.network_type,
                                        progress=self.publish)
        if graph is None:
            self._publish_fetch_error(self._layer_error_kind())
            return

        graph_proj = ox.project_graph(graph)
        edge_count = graph_proj.number_of_edges()
        partial = [name for name, value in (("water", water), ("parks", parks))
                   if value is None]
        label = f"{s.city}, {s.country}".strip(", ") or "Poster"
        with self.lock:
            self.data = FetchedData(graph=graph, water=water, parks=parks,
                                    point=(point[0], point[1]), graph_proj=graph_proj)
            self._record_loaded(s, radius, label, edge_count, partial)
        self.publish("done", {"kind": "load", "label": label, "partial": partial,
                              "edge_count": edge_count})

    def _run_feature_retry(self) -> None:
        """§4.4: refetch only water and parks -- the two cheap queries."""
        with self.lock:
            data, loaded = self.data, self.loaded
            radius = loaded.radius if loaded else fetch_radius(self.settings,
                                                               self.resolved.size)
        if data is None:
            # Only reachable by hand -- the retry button lives inside the
            # partial-layers notice -- but a job that returns without a terminal
            # event leaves the stage spinning.
            self._publish_fetch_error("generic", detail="Nothing is loaded to retry.")
            return

        point = data.point
        self.publish("fetch_start")
        water = fetch_features(point, radius, WATER_TAGS, "water", progress=self.publish)
        parks = fetch_features(point, radius, PARK_TAGS, "parks", progress=self.publish)
        partial = [name for name, value in (("water", water), ("parks", parks))
                   if value is None]
        with self.lock:
            self.data = FetchedData(graph=data.graph, water=water, parks=parks,
                                    point=point, graph_proj=data.graph_proj)
            if self.loaded is not None:
                self.loaded.partial_layers = tuple(partial)
        self.publish("done", {"kind": "layers", "partial": partial})


_CREATE_LOCK = threading.Lock()


def get_session(app) -> StudioSession:
    """The app's one session, created on first use -- once, under any race."""
    with _CREATE_LOCK:
        if not hasattr(app.state, "session"):
            app.state.session = StudioSession()
        return app.state.session
