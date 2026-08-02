"""Optional progress callbacks for the fetch/render pipeline.

The CLI prints and uses tqdm; the Studio server needs structured stages it can
stream over SSE. Both paths call emit(), which is a no-op when progress is None,
so the CLI is unaffected. Callbacks may be invoked from worker threads (the OSM
fetch pool runs two), so implementations must be thread-safe.

Event names are normative -- see the design spec:
    geocode_start, geocode_done{cached, lat, lon}, fetch_start,
    fetch_layer_done{layer, cached, ok, error}, render_start{edge_count},
    save_start, done, error{kind, message}
"""

from typing import Callable, Optional

ProgressFn = Callable[[str, dict], None]


def emit(progress: Optional[ProgressFn], event: str, **payload) -> None:
    """Deliver one progress event, or do nothing when no callback is installed."""
    if progress is not None:
        progress(event, payload)
