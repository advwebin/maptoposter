"""OSM data access: geocoding, caching, and concurrent fetching."""

import hashlib
import json
import os
import pickle
import socket
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import cast

import osmnx as ox
from geopandas import GeoDataFrame
from networkx import MultiDiGraph
from tqdm import tqdm

from progress import ProgressFn, emit

# Anchored to this file, not to the cwd. `maptoposter-ui` is a console script
# and the CLI runs from wherever the user is standing, so a relative "cache"
# means the same city is downloaded again per directory -- and it means the
# UI's Clear cache button empties a folder that is not the one being filled,
# in a directory full of somebody else's files. $CACHE_DIR still wins.
CACHE_DIR_PATH = os.environ.get("CACHE_DIR") or str(Path(__file__).resolve().parent
                                                    / "cache")
CACHE_DIR = Path(CACHE_DIR_PATH)
try:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
except OSError:
    # A read-only install directory. The fetch path creates the folder when it
    # has something to write and reports the failure there; importing the
    # module must not be the thing that dies.
    pass

# Persistent OSMnx response cache: repeat renders of the same city skip the network.
ox.settings.use_cache = True
if "CACHE_DIR" in os.environ:
    ox.settings.cache_folder = str(CACHE_DIR / "osmnx")
else:
    ox.settings.cache_folder = str(Path.home() / ".cache" / "maptoposter")

WATER_TAGS = {"natural": ["water", "bay", "strait"], "waterway": "riverbank"}
# Greenery. Measured on Venice (2 km): the previous {"leisure": "park",
# "landuse": "grass"} pair captured 187 of 433 greenery polygons and 15 of the
# 17 green polygons in the rendered frame were dropped -- leisure=garden alone
# is 40% of in-frame green area, and landuse=forest + natural=wood (the dominant
# green of most inland cities) were absent entirely.
#
# natural=wetland is deliberately excluded: it is 87% of Venice's "green" area,
# it renders above water (zorder 0.8 vs 0.5), and OSMnx returns relations
# unclipped -- Laguna Sud alone is 130 km2 and would flood the poster green.
PARK_TAGS = {
    "leisure": ["park", "garden", "nature_reserve", "recreation_ground"],
    "landuse": ["grass", "forest", "meadow", "village_green", "cemetery",
                "allotments", "orchard", "vineyard"],
    "natural": ["wood", "scrub", "heath", "grassland"],
}

# Do NOT raise this. The public Overpass API grants exactly 2 concurrent slots per IP
# (its /api/status reports "Rate limit: 2"). Exceeding that does not queue politely: OSMnx's
# _get_overpass_pause() asks the server how long until a slot frees and then sleeps for that
# long, per thread, with no client-side coordination. Measured cold on identical queries
# (Bruges, dist=700): 3 workers took 70-79s versus 10s fully sequential.
#
# Caveat for whoever tunes this next: even 2 workers is not reliably faster than sequential
# against the public endpoint, because the slot allowance is shared with the pause probes and
# shrinks as a client accumulates rate-limit debt. Re-measure before assuming concurrency helps.
# The dependable speed win in this module is the persistent response cache, not the threads.
MAX_FETCH_WORKERS = 2


class CacheError(Exception):
    """
    Raised when a cache operation fails.

    Note: the pickle cache below is written and read exclusively by this tool inside
    the local, gitignored CACHE_DIR. It never ingests third-party pickles. Pickle is
    used because OSMnx graphs and GeoDataFrames are not JSON-serialisable.
    """


def _cache_path(key: str) -> str:
    """
    Generate a safe cache file path from a cache key.

    Args:
        key: Cache key identifier

    Returns:
        Path to cache file with .pkl extension
    """
    safe = key.replace(os.sep, "_")
    return os.path.join(CACHE_DIR, f"{safe}.pkl")


def cache_get(key: str):
    """
    Retrieve a cached object by key.

    Args:
        key: Cache key identifier

    Returns:
        Cached object if found, None otherwise

    Raises:
        CacheError: If cache read operation fails
    """
    try:
        path = _cache_path(key)
        if not os.path.exists(path):
            return None
        with open(path, "rb") as f:
            return pickle.load(f)
    except Exception as e:
        raise CacheError(f"Cache read failed: {e}") from e


def cache_set(key: str, value):
    """
    Store an object in the cache.

    Args:
        key: Cache key identifier
        value: Object to cache (must be picklable)

    Raises:
        CacheError: If cache write operation fails
    """
    try:
        if not os.path.exists(CACHE_DIR):
            os.makedirs(CACHE_DIR)
        path = _cache_path(key)
        with open(path, "wb") as f:
            pickle.dump(value, f, protocol=pickle.HIGHEST_PROTOCOL)
    except Exception as e:
        raise CacheError(f"Cache write failed: {e}") from e


def cache_get_or_miss(key: str):
    """
    cache_get, but a corrupt or unreadable entry degrades to a miss.

    fetch_all surfaces worker exceptions through future.result(), so a single
    damaged .pkl would otherwise abort all three fetches. Refetching is always
    a valid recovery: the cache is derived data.
    """
    try:
        return cache_get(key)
    except CacheError as e:
        print(f"{e} — ignoring cached entry and refetching")
        return None


# Substrings that identify the two causes worth wording differently in the UI.
# Everything else is generic -- guessing wrong is worse than saying "something".
#
# Every marker here has to be long enough to be a sentence fragment rather than a
# token, because these are matched against the whole message. "429" matched the
# elapsed time in "timed out after 14290 ms" and the longitude in a bbox; "slot"
# matched "__slots__ conflict". Both promoted an unrelated bug to "you are being
# throttled, wait it out" -- the one piece of advice that costs the user minutes.
_OFFLINE_MARKERS = (
    "failed to establish a new connection", "temporary failure in name resolution",
    "nodename nor servname", "name or service not known", "network is unreachable",
    "getaddrinfo failed", "connection reset", "connection refused",
    # requests.exceptions.ConnectionError subclasses OSError, not the builtin
    # ConnectionError, so isinstance below misses the commonest real failure --
    # "Max retries exceeded (Caused by ...)" says nothing else we can match on.
    # The classifier folds in type(exc).__name__, so the class name catches it.
    "connectionerror",
)
_THROTTLED_MARKERS = (
    "too many requests", "rate limit", "slot available", "slot-limited",
    "pausing", "server load",
)


def classify_fetch_error(exc: BaseException) -> str:
    """
    Classify a fetch failure as 'offline', 'throttled' or 'generic'.

    Telling people the public Overpass endpoint is throttling them -- it grants
    two slots per IP and accumulates rate-limit debt (see MAX_FETCH_WORKERS) --
    is what stops them hammering retry and making it worse.
    """
    text = f"{type(exc).__name__}: {exc}".lower()
    if isinstance(exc, (ConnectionError, socket.gaierror)):
        return "offline"
    if any(marker in text for marker in _OFFLINE_MARKERS):
        return "offline"
    if any(marker in text for marker in _THROTTLED_MARKERS):
        return "throttled"
    return "generic"


def get_coordinates(city, country, progress: ProgressFn | None = None):
    """City/country -> (lat, lon) via OSMnx's cached, rate-limited Nominatim geocoder."""
    emit(progress, "geocode_start")
    key = f"coords_{city.lower()}_{country.lower()}"
    cached = cache_get_or_miss(key)
    if cached:
        print(f"✓ Using cached coordinates for {city}, {country}")
        emit(progress, "geocode_done", cached=True, lat=cached[0], lon=cached[1])
        return cached

    print("Looking up coordinates...")
    try:
        lat, lon = ox.geocoder.geocode(f"{city}, {country}")
    except Exception as e:
        raise ValueError(f"Could not find coordinates for {city}, {country}: {e}") from e

    print(f"✓ Coordinates: {lat}, {lon}")
    try:
        cache_set(key, (lat, lon))
    except CacheError as e:
        print(e)
    emit(progress, "geocode_done", cached=False, lat=lat, lon=lon)
    return (lat, lon)


def fetch_graph(point, dist: int, network_type="all",
                progress: ProgressFn | None = None) -> MultiDiGraph | None:
    """Fetch the street network, using the pickle cache when possible."""
    lat, lon = point
    key = f"graph_{lat}_{lon}_{dist}_{network_type}"
    cached = cache_get_or_miss(key)
    if cached is not None:
        print("✓ Using cached street network")
        emit(progress, "fetch_layer_done", layer="streets", cached=True, ok=True, error=None)
        return cast(MultiDiGraph, cached)

    try:
        g = ox.graph_from_point(
            point, dist=dist, dist_type="bbox",
            network_type=network_type, truncate_by_edge=True,
        )
        try:
            cache_set(key, g)
        except CacheError as e:
            print(e)
        emit(progress, "fetch_layer_done", layer="streets", cached=False, ok=True, error=None)
        return g
    except Exception as e:
        print(f"OSMnx error while fetching graph: {e}")
        emit(progress, "fetch_layer_done", layer="streets", cached=False, ok=False,
             error=classify_fetch_error(e))
        return None


def _tag_fingerprint(tags: dict) -> str:
    """
    Short stable hash of a tag dict, for cache keys.

    The old key was "_".join(tags.keys()), which made tag *values* invisible:
    widening WATER_TAGS["natural"] from "water" to ["water", "bay", "strait"]
    (commit 6bf8bf3) left every warm cache serving pre-bay data forever, with no
    warning. Hashing keys *and* values means a value change is a new key and
    refetches exactly once. Old entries become unreachable; stale .pkl files in
    CACHE_DIR are safe to delete.
    """
    canonical = {
        key: sorted(value) if isinstance(value, (list, tuple)) else [value]
        for key, value in sorted(tags.items())
    }
    blob = json.dumps(canonical, sort_keys=True).encode("utf-8")
    return hashlib.sha1(blob).hexdigest()[:8]


def fetch_features(point, dist: int, tags, name,
                   progress: ProgressFn | None = None) -> GeoDataFrame | None:
    """Fetch polygon features (water, parks), using the pickle cache when possible."""
    lat, lon = point
    key = f"{name}_{lat}_{lon}_{dist}_{_tag_fingerprint(tags)}"
    cached = cache_get_or_miss(key)
    if cached is not None:
        print(f"✓ Using cached {name}")
        emit(progress, "fetch_layer_done", layer=name, cached=True, ok=True, error=None)
        return cast(GeoDataFrame, cached)

    try:
        data = ox.features_from_point(point, tags=tags, dist=dist)
        try:
            cache_set(key, data)
        except CacheError as e:
            print(e)
        emit(progress, "fetch_layer_done", layer=name, cached=False, ok=True, error=None)
        return data
    except Exception as e:
        print(f"OSMnx error while fetching {name}: {e}")
        emit(progress, "fetch_layer_done", layer=name, cached=False, ok=False,
             error=classify_fetch_error(e))
        return None


def fetch_all(
    point, dist: int, network_type="all", progress: ProgressFn | None = None
) -> tuple[MultiDiGraph | None, GeoDataFrame | None, GeoDataFrame | None]:
    """
    Fetch streets, water, and parks concurrently. Returns (graph, water, parks).

    Runs at most MAX_FETCH_WORKERS requests in flight (see the note on that constant).
    The graph is submitted first because it is the slowest and largest query, so it
    starts immediately while the third task waits for a free worker.

    `progress` fires from the worker threads, so it must be thread-safe. Layers
    complete out of order -- that is the truth the UI's stage list reflects.
    """
    emit(progress, "fetch_start")
    with tqdm(
        total=3,
        desc="Fetching map data",
        unit="step",
        bar_format="{l_bar}{bar}| {n_fmt}/{total_fmt}",
    ) as pbar:
        with ThreadPoolExecutor(max_workers=MAX_FETCH_WORKERS) as pool:
            futures = {
                pool.submit(fetch_graph, point, dist, network_type=network_type,
                            progress=progress): "streets",
                pool.submit(fetch_features, point, dist, WATER_TAGS, "water",
                            progress=progress): "water",
                pool.submit(fetch_features, point, dist, PARK_TAGS, "parks",
                            progress=progress): "parks",
            }
            results = {}
            for future in as_completed(futures):
                results[futures[future]] = future.result()
                pbar.update(1)
    return results["streets"], results["water"], results["parks"]
