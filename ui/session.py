"""The single in-memory session. One process, one user, one poster in progress."""

import io
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from typing import Iterator

import matplotlib.pyplot as plt
import osmnx as ox
from lat_lon_parser import parse
from matplotlib.figure import Figure

from font_management import download_google_font, load_fonts
from layout import LogoSpec
from osm_fetch import (
    PARK_TAGS,
    WATER_TAGS,
    classify_fetch_error,
    fetch_all,
    fetch_features,
    get_coordinates,
)
from render import FetchedData, RenderOptions, render_poster_figure, save_figure
from themes import load_theme
from ui import copy
from ui.catalog import CURATED_FONTS
from ui.events import EventBus
from ui.export import write_poster
from ui.logo import MEDIA_TYPE_BY_FORMAT, LogoUpload
from ui.logo import discard as discard_logo
from ui.renderqueue import RenderQueue
from ui.settings import (
    Resolved,
    Settings,
    coordinate_errors,
    fetch_radius,
    place_key,
    resolve_settings,
    settings_response,
)

# Worst wins when several layers fail for different reasons: "your connection is
# down" also explains a throttle, but "wait a minute and try again" is actively
# wrong advice for a dead connection.
_ERROR_SEVERITY = {"generic": 0, "throttled": 1, "offline": 2}

# layout.LOGO_POSITIONS has no bottom-centre anchor, so §3.5's "moves to bottom
# centre" lands on the nearest thing compute_logo_box can express. The UI still
# shows the spec's note and its Undo link (Task 16).
FALLBACK_ANCHOR = "bottom-left"

# The picker's first entry is the three Roboto weights bundled in the repo
# (§2.4). It is not a Google Fonts family, so it must never be downloaded --
# taken from the list rather than retyped, because a mismatch here silently
# sends "Roboto (bundled)" to fonts.googleapis.com and shows a font error for
# the one family that can never fail.
BUNDLED_FAMILY = CURATED_FONTS[0]


def _partial_message(partial) -> dict:
    """
    §4.4's wording, carried by the event that reports the state.

    Showing the notice is the client's job; writing the sentence is not. Every
    other message on screen comes from ui/copy.py, and a second copy of this one
    living in JavaScript is a second place for it to drift out of §5.
    """
    return copy.formatted(copy.PARTIAL_LAYERS) if partial else {}


@dataclass
class LoadedMap:
    """What the last successful OSM job produced."""

    key: tuple
    radius: int
    label: str
    edge_count: int = 0
    partial_layers: tuple = field(default_factory=tuple)
    # §3.6's banner names the city and the area that are on screen. The key
    # carries both, but lower-cased and positional -- "showing lisbon at 18 km"
    # is not a sentence anyone should have to read.
    city: str = ""
    distance: int = 0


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
        self.logo: LogoUpload | None = None
        self.last_export: dict | None = None
        self._exports = 0
        self._exporting = False
        self.events = EventBus()
        self.renders = RenderQueue()
        self._job: threading.Thread | None = None
        # Which run a job's last word belongs to. The bus replays its history to
        # every reconnecting client, and two loads of the same city produce
        # byte-identical done payloads -- without a marker the client cannot
        # tell the replay of the first from the arrival of the second. Same
        # reason export results carry export_id.
        self._runs = 0
        self._run_id = 0
        self._layers: dict = {}
        self._job_done = threading.Event()
        self._job_done.set()
        # Its own lock: resolving a family can spend ten seconds on Google
        # Fonts, and `lock` may not be held for anything that slow.
        self._font_lock = threading.Lock()
        self._font_family: str | None = None
        self._font_error: dict | None = None
        self.fonts: dict | None = load_fonts()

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
                "city": self.loaded.city, "distance": self.loaded.distance}

    def forget_loaded(self) -> None:
        """
        Drop the last OSM job's record, and the data it produced (§2.7).

        Clearing the cache deletes the download this map was made from, but the
        session's claim that the city is "already loaded" outlives the files:
        needs_fetch stays False, the Load button stays disabled on "This map is
        already loaded", and there is no way left to fetch the city whose
        download was just deleted.

        Forgetting the whole job rather than only flipping needs_fetch, because
        §3.6's three staleness signals are one verdict: needs_fetch drives the
        button, the dirty dot and the stale banner together, and the banner's
        sentence is about settings the user changed. Nobody changed anything
        here. With the job forgotten, all three are simply off, the button
        reads "Load city" again, and the stage goes back to §3.1's invitation --
        which is what a button labelled "Clear cache" said it would do.
        """
        with self.lock:
            self.data = None
            self.loaded = None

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
                                    partial_layers=tuple(partial),
                                    city=s.city.strip() or label,
                                    distance=s.distance)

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

    def _publish_terminal(self, event: str, payload: dict) -> None:
        """
        A job's last word, stamped with the run that produced it.

        Every one of these is replayed to a client that reconnects, so the
        client has to be able to tell "this is the job I am waiting for" from
        "this is the job I already handled, again". Nothing else distinguishes
        them: reload the same city after a cache clear and the payload is
        identical down to the edge count.
        """
        self.publish(event, {**payload, "run_id": self._run_id})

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
            # Minted here rather than in start_load, so the retry path is marked
            # too: its done event is replayed on exactly the same terms.
            self._runs += 1
            self._run_id = self._runs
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
                self._publish_terminal("error",
                                       {"kind": kind,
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
        self._publish_terminal("error", payload)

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
        # Manual coordinates never reach the geocoder at all: lat_lon_parser
        # raises the same ValueError from inside _resolve_point, and the country
        # field had nothing to do with it (§4.7).
        bad = coordinate_errors(s) if s.has_coordinates else []
        if bad:
            self._publish_terminal("error", {**bad[0], "kind": "coordinates",
                                             "detail": str(exc)})
            return
        kind = classify_fetch_error(exc)
        if kind != "generic":
            self._publish_fetch_error(kind, detail=str(exc))
            return
        self._publish_terminal("error",
                               {"kind": "geocode", "field": "country",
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
        self._publish_terminal("done", {"kind": "load", "label": label,
                                        "partial": partial,
                                        "edge_count": edge_count,
                                        **_partial_message(partial)})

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
        self._publish_terminal("done", {"kind": "layers", "partial": partial,
                                        **_partial_message(partial)})

    # -- rendering --------------------------------------------------------

    def load_session_fonts(self, settings: Settings | None = None) -> dict | None:
        """
        Resolve the selected family, caching per family (§4.6).

        load_fonts downloads up to three weights with a 10 s timeout and falls
        back to Roboto on failure; the UI must never claim a font it isn't
        using, so a failure is recorded and surfaced.

        Which is why the download is called directly. load_fonts swallows the
        failure -- it returns the bundled Roboto for a family that does not
        exist on Google Fonts, and returns None only when the repo's own font
        files are missing -- so asking it would leave §4.6's message
        unreachable and the select claiming a font nothing is drawn in.

        The failure is also announced on the bus. This runs on the render
        worker, several seconds after the settings POST that asked for the
        family has already been answered, so the echo the panel is holding
        cannot know about it -- and nothing else would make the panel re-ask.
        The family is carried with the verdict because the user may have moved
        on to another one while the download was timing out.
        """
        s = settings if settings is not None else self.settings
        family = s.font_family
        with self._font_lock:
            if family == self._font_family:
                return self.fonts
            self._font_error = None
            # "Roboto" is the bundled family under its own name, and
            # load_fonts has always treated it as local rather than fetching
            # the Google copy of it.
            if not family or family == BUNDLED_FAMILY or family.lower() == "roboto":
                self.fonts = load_fonts()
            else:
                fonts = download_google_font(family)
                if fonts is None:
                    self._font_error = {"family": family,
                                        **copy.formatted(copy.FONT_NOT_FOUND,
                                                         family=family)}
                    fonts = load_fonts()
                self.fonts = fonts
            self._font_family = family
            failure = self._font_error
            resolved = self.fonts
        # Outside the lock: publish() takes the bus lock and hands the frame to
        # every open stream, and no other order of those two locks exists.
        if failure is not None:
            self.publish("font_error", dict(failure))
        return resolved

    def font_error(self) -> dict | None:
        """
        The last font failure, with the family it was about (§4.6).

        Deliberately lock-free. settings_response calls this on every POST
        /api/settings, from inside `lock`; load_session_fonts holds _font_lock
        across a Google Fonts download, which is up to forty seconds over three
        weights. Taking the lock here would freeze every local change in the
        panel for the length of a download -- the exact opposite of §3.4, and
        over the one control that caused it.

        Safe without it because _font_error is only ever rebound, never mutated
        in place: a reader sees the whole previous verdict or the whole new one,
        and the copy is made from the reference it read rather than from the
        attribute, so a concurrent rebind cannot tear it.
        """
        error = self._font_error
        return dict(error) if error is not None else None

    def set_logo(self, upload: LogoUpload | None) -> None:
        """
        Install an upload, deleting whatever it replaces.

        The session owns the temp file, so the swap and the delete are one step
        under the lock: two of these arrive on two threadpool threads if the
        user picks a second file while the first is still uploading, and an
        interleaving that assigns one and deletes the other leaves the renderer
        pointed at a path that no longer exists.

        An export or preview already in flight holds the old path and reads it
        when it gets to the logo, so replacing a logo mid-render can fail that
        one render. It is a preview the panel is about to supersede anyway
        (newest wins), and the alternative is refcounting temp files against
        jobs that may never run.
        """
        with self.lock:
            if self.logo is not None and (upload is None
                                          or upload.path != self.logo.path):
                discard_logo(self.logo)
            self.logo = upload

    def logo_summary(self) -> dict | None:
        """What the panel shows about the current logo. No path: §4.5 shows a
        name, and the temp path is server-side plumbing."""
        with self.lock:
            if self.logo is None:
                return None
            return {"filename": self.logo.filename, "width": self.logo.width,
                    "height": self.logo.height, "format": self.logo.fmt}

    def logo_notices(self) -> list:
        """
        §4.5's notices about the logo that is installed now.

        Carried in the settings echo alongside logo_summary because the upload
        response is the only other place they exist, and a page that reloads
        never saw it: without this the JPEG-transparency hint disappears while
        the JPEG it is about is still on the poster.
        """
        with self.lock:
            if self.logo is None:
                return []
            return [dict(notice) for notice in self.logo.notices]

    def logo_file(self) -> tuple[str, str] | None:
        """
        (path, media type) of the stored logo, for GET /api/logo.

        The panel shows the file the user just picked from an object URL it
        made itself; a page booting into a session that already has a logo has
        no such file, and the temp path is not something a browser may be given.
        """
        with self.lock:
            if self.logo is None:
                return None
            return (self.logo.path,
                    MEDIA_TYPE_BY_FORMAT.get(self.logo.fmt, "application/octet-stream"))

    def logo_spec(self, settings: Settings | None = None,
                  resolved: Resolved | None = None) -> LogoSpec | None:
        """
        The LogoSpec for the current settings, with §3.5's fallback applied.

        compute_logo_box anchors above-title to lay.title_y, which only exists
        when the title block is at the bottom; with top or none it silently
        falls back to y = 0.07. Rather than ship that surprise, the anchor is
        substituted here and the UI says so.
        """
        if self.logo is None:
            return None
        if settings is None or resolved is None:
            settings, resolved = self._snapshot()
        position = settings.logo_position
        if position == "above-title" and not resolved.above_title_enabled:
            position = FALLBACK_ANCHOR
        return LogoSpec(path=self.logo.path, position=position,
                        size=settings.logo_size,
                        opacity=settings.logo_opacity)

    def _snapshot(self) -> tuple[Settings, Resolved]:
        """The settings/resolved pair read as the one value it is."""
        with self.lock:
            return self.settings, self.resolved

    def render_data(self) -> FetchedData:
        """Loaded data, or the placeholder poster's empty frame (§3.1)."""
        with self.lock:
            data = self.data
        if data is not None:
            return data
        return FetchedData(graph=None, water=None, parks=None, point=(0.0, 0.0))

    def render_options(self, *, preview: bool) -> RenderOptions:
        """
        Everything that turns this session's data into one specific poster.

        The lock is held only across the read of the settings/resolved pair:
        resolving a font may go to the network and rendering is slower still,
        and a settings POST must not wait for either.
        """
        s, resolved = self._snapshot()
        size = resolved.size
        if preview:
            # 1:1 figure-fraction mapping for the drag targets -- no tight bbox.
            size = replace(size, exact_pixels=True)
        return RenderOptions(
            theme=load_theme(s.theme), size=size,
            # The user's RAW distance. render_poster_figure applies the aspect
            # compensation itself; fetch_radius is the fetcher's number, and
            # passing that here would compensate twice and crop the poster to a
            # fraction of the area asked for.
            dist=s.distance,
            display_city=s.poster_city,
            display_country=s.poster_country,
            text_position=s.text_position,
            fade_enabled=s.fade_enabled,
            fade_height=s.fade_height,
            fade_opacity=s.fade_opacity,
            logo=self.logo_spec(s, resolved),
            fonts=self.load_session_fonts(s),
        )

    @contextmanager
    def _figure(self, options: RenderOptions) -> Iterator[Figure]:
        """
        Render one figure and close it, whatever happens next.

        pyplot's figure registry is global and process-lived, so a figure
        abandoned by a raising save is never collected -- someone retrying a
        failing export leaks a full-resolution canvas per attempt.
        render_poster_figure can also raise part way through, after creating
        the figure but before returning it, which is why the sweep is taken
        around the call rather than only around the figure it hands back.

        Diffing the global registry is only sound because every figure in this
        process is made on the render worker, so that is checked rather than
        assumed: off the worker the sweep would close another thread's figure,
        and pyplot would be racing anyway.
        """
        assert threading.get_ident() == self.renders.worker_ident, \
            "matplotlib work must run on the render worker"
        existing = set(plt.get_fignums())
        try:
            yield render_poster_figure(self.render_data(), options,
                                       progress=self.publish)
        finally:
            for number in set(plt.get_fignums()) - existing:
                plt.close(number)

    def preview_png(self) -> bytes:
        """
        The current settings as a PREVIEW_DPI PNG. Runs on the render worker.

        Always the exact-pixel save path: the preview image's pixels have to map
        1:1 onto figure fractions or the drag targets land in the wrong place.
        The CLI's --preview keeps its tight-bbox crop.
        """
        options = self.render_options(preview=True)
        with self._figure(options) as fig:
            buffer = io.BytesIO()
            save_figure(fig, buffer, options.size, "png",
                        facecolor=options.theme["bg"], preview=True,
                        progress=self.publish)
            return buffer.getvalue()

    @contextmanager
    def export_slot(self) -> Iterator[bool]:
        """
        Claim the one export slot, or report that it is taken.

        Exports are never dropped, so without this a double-click queues two
        full-resolution renders and writes two files a second apart -- the
        second of which nobody asked for. Same shape as the OSM job's guard
        (§4.5): the check and the claim are one atomic step, because both
        clicks land on their own threadpool thread.
        """
        with self.lock:
            claimed = not self._exporting
            self._exporting = True
        try:
            yield claimed
        finally:
            if claimed:
                with self.lock:
                    self._exporting = False

    def is_exporting(self) -> bool:
        """
        Whether the one export slot is claimed, read under the lock.

        Callers act on this: /api/cache/clear refuses while an export is in
        flight, and it decides that under the same lock export_slot claims
        itself under, so the answer cannot go stale between the two.
        """
        with self.lock:
            return self._exporting

    def export_poster(self) -> dict:
        """
        Render fresh at full resolution and write the file. Runs on the worker.

        Never the preview upscaled: preview pixels are a 96 DPI approximation
        with a 1:1 figure-fraction mapping the drag targets need, and printing
        one would be printing the approximation.

        The failure path is deliberately silent on the event bus. An export is
        never superseded, so the request that started it is still open and gets
        the whole message; publishing it as well would show it twice, and the
        bus replays its last events to every reconnecting client -- which would
        resurrect a failure the user already dismissed.
        """
        # One snapshot for the filename, so the name describes the settings the
        # panel had when it asked. render_options takes its own, a moment later.
        s, _ = self._snapshot()
        options = self.render_options(preview=False)
        with self._figure(options) as fig:
            result = write_poster(fig, options, s.city, s.theme, s.format,
                                  progress=self.publish)
        with self.lock:
            self._exports += 1
            # A run marker, because the done event below is replayed to anyone
            # who reconnects and two exports one second apart share a filename.
            result = {**result, "export_id": self._exports}
            self.last_export = result
        self.publish("done", {"kind": "export", **result})
        return result


_CREATE_LOCK = threading.Lock()


def get_session(app) -> StudioSession:
    """The app's one session, created on first use -- once, under any race."""
    with _CREATE_LOCK:
        if not hasattr(app.state, "session"):
            app.state.session = StudioSession()
        return app.state.session
