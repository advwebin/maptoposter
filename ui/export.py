"""Full-resolution export, plus the two things a *local* app can offer that a
hosted one cannot: the file already on disk, and a way to reveal it."""

import os
import re
import subprocess
import sys
import tempfile
import threading
from pathlib import Path, PurePath

from matplotlib.figure import Figure

import create_map_poster
from progress import ProgressFn
from render import RenderOptions, save_figure
from ui import catalog, copy
# Read on every call, so a test -- or a future setting -- can move the folder.
from ui.catalog import POSTERS_DIR

# {city_slug}_{theme}_{YYYYMMDD}_{HHMMSS}[_n].{ext} -- generate_output_filename's
# own shape, plus the counter that keeps two exports inside one second apart.
# The slug is a lowercased city with spaces underscored, so it may hold anything
# a city name may hold, in any script; the timestamp is the part that makes this
# a name *this server produced* rather than any file in the folder. Separators
# and NULs are excluded so a name can never address a subdirectory.
POSTER_NAME = re.compile(r"[^/\\\x00]+_\d{8}_\d{6}(?:_\d+)?\.(?:png|svg|pdf)",
                         re.IGNORECASE)

# Bytes land in a `.{poster name}.{unique}.part` file and are renamed into
# place. The leading dot is what keeps an export killed mid-write from leaving
# something that reads as a poster in a folder the user browses.
TEMP_SUFFIX = ".part"


class ExportError(RuntimeError):
    """A write failure, carrying the §5 message the UI shows."""

    def __init__(self, payload: dict) -> None:
        super().__init__(payload.get("title", "Export failed"))
        self.payload = payload


def safe_detail(text: str) -> str:
    """
    An exception message with server-side temp paths cut down to file names.

    These strings are shown to the user, and a temp path in one is plumbing: an
    unreadable logo names the upload's temp file, not the file the user picked,
    and pointing at it sends them looking for something that no longer exists.
    Only the temp directory is rewritten -- a blanket path pattern would also
    eat the URLs in font errors, which are the actionable half of the sentence.
    """
    roots = {tempfile.gettempdir(), os.path.realpath(tempfile.gettempdir())}
    pattern = "|".join(re.escape(root.rstrip("/\\")) + r"[^\s'\"]*"
                       for root in sorted(roots) if root.strip("/\\"))
    if not pattern:
        return text
    return re.sub(pattern, lambda m: os.path.basename(m.group(0)) or m.group(0), text)


_NAMING_LOCK = threading.Lock()


def poster_filename(city: str, theme_name: str, fmt: str) -> str:
    """
    The CLI's own filename for this poster -- taken from the CLI, not re-spelled.

    §3.7 asks for files indistinguishable from the ones create_map_poster.py
    writes, so generate_output_filename is the only place the shape exists. It
    joins onto create_map_poster.POSTERS_DIR, which is relative to the cwd, and
    `maptoposter-ui` is a console script: the cwd is wherever the user was
    standing when they typed it. So the constant is pointed at this module's
    folder for the length of the call -- which also makes the directory it
    creates the right one -- and put back afterwards, because the CLI shares
    this process in the test suite. The lock keeps two exports out of that
    window; renders are serialised on one worker today, and this invariant
    should not silently depend on that staying true.

    Only the name survives the call. A city is free text: "a/b" slugs to "a/b"
    and lands in a filename carrying a separator, and os.path.join drops the
    folder entirely for a slug that starts with one. Taking the last component
    is what stops a city name choosing the directory.
    """
    with _NAMING_LOCK:
        original = create_map_poster.POSTERS_DIR
        create_map_poster.POSTERS_DIR = str(POSTERS_DIR)
        try:
            path = create_map_poster.generate_output_filename(city or "poster",
                                                              theme_name, fmt)
        finally:
            create_map_poster.POSTERS_DIR = original
    return PurePath(path).name


def _discard(path: Path | None) -> None:
    """Remove a temp file, without turning cleanup into the reported failure."""
    if path is None:
        return
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def _unique(path: Path) -> Path:
    """
    `path`, or the first free `name_2`, `name_3`... beside it.

    generate_output_filename's timestamp has one-second resolution, so two
    exports in the same second collide -- and os.replace would silently
    overwrite the first, which is the one failure mode where the user is told a
    file was written and it is not the file they were shown.
    """
    if not path.exists():
        return path
    for number in range(2, 1000):
        candidate = path.with_name(f"{path.stem}_{number}{path.suffix}")
        if not candidate.exists():
            return candidate
    return path


def _write_detail(exc: OSError, final: Path | None) -> str:
    """
    The errno text, talking about the file the user asked for.

    Both the temp file and the *failure to create* it name a path built from
    the poster's name with a dot in front. Neither is a thing the user can act
    on, and both are gone by the time they read the message, so anything with
    that prefix is rewritten to the poster's own path before the tempdir sweep.
    """
    text = str(exc)
    if final is not None:
        # A lambda, not a replacement string: a Windows path is full of
        # backslashes and re.sub reads those as group references.
        temp_prefix = re.escape(str(final.parent / f".{final.name}"))
        text = re.sub(temp_prefix + r"[^\s'\"]*", lambda _: str(final), text)
    return safe_detail(text)


def write_poster(fig: Figure, options: RenderOptions, city: str, theme_name: str,
                 fmt: str, progress: ProgressFn | None = None) -> dict:
    """
    Save a rendered figure into posters/ under the CLI's own filename shape.

    The bytes go to a temp file in the same directory and are renamed into
    place, because os.replace is atomic within a filesystem and fig.savefig is
    not. Ctrl-C bounds the server's shutdown at three seconds while the render
    worker is a daemon thread, so an export can genuinely be cut off mid-write:
    the failure mode this rules out is a file at the real name, in the folder
    the user opens, holding half a poster.
    """
    directory = Path(POSTERS_DIR)
    temp: Path | None = None
    final: Path | None = None
    try:
        directory.mkdir(parents=True, exist_ok=True)
        final = _unique(directory / poster_filename(city, theme_name, fmt))
        handle, raw = tempfile.mkstemp(dir=directory, prefix=f".{final.name}.",
                                       suffix=TEMP_SUFFIX)
        os.close(handle)
        temp = Path(raw)
        save_figure(fig, temp, options.size, fmt, facecolor=options.theme["bg"],
                    progress=progress)
        os.replace(temp, final)
        size = final.stat().st_size
    except OSError as exc:
        _discard(temp)
        raise ExportError({"kind": "write", **copy.formatted(copy.EXPORT_WRITE_FAIL),
                           "detail": _write_detail(exc, final)}) from exc
    except BaseException:
        # KeyboardInterrupt lands here, and so does anything matplotlib raises.
        # Neither leaves the temp file behind; both are reported by the caller.
        _discard(temp)
        raise
    return {"filename": final.name, "path": str(final.resolve()), "bytes": size,
            "format": fmt}


def safe_poster_path(name: str) -> Path | None:
    """
    Resolve a download or reveal request inside posters/, or None.

    The server is local, but "local" is not "trusted": a browser tab can ask
    for anything, so the name must look like one this server generated *and*
    resolve inside the folder. Both, not either -- the pattern alone would let
    a symlink planted in posters/ read anything on the disk, and the folder
    check alone would hand over whatever else the user keeps in there.
    """
    if not name or not POSTER_NAME.fullmatch(name):
        return None
    root = Path(POSTERS_DIR).resolve()
    try:
        candidate = (root / name).resolve()
        if not candidate.is_relative_to(root) or not candidate.is_file():
            return None
    except OSError:
        return None
    return candidate


def reveal_in_file_manager(path: Path) -> None:
    """
    Show the exported file in the platform's file manager (§3.7).

    A list, never a string: the name in it came from a city the user typed, and
    `check=False` because a missing file manager is not worth failing a request
    that has already written the poster.
    """
    if sys.platform == "darwin":
        subprocess.run(["open", "-R", str(path)], check=False)
    elif os.name == "nt":
        subprocess.run(["explorer", f"/select,{path}"], check=False)
    else:
        subprocess.run(["xdg-open", str(path.parent)], check=False)


def reveal_posters_dir() -> None:
    """
    Open the output folder itself (§2.7's Open button, before any export).

    Not reveal_in_file_manager with the folder handed to it: all three of its
    branches take a *sibling* view of what they are given -- `open -R` and
    `explorer /select,` select the thing inside its parent, and the Linux branch
    opens `path.parent` outright -- so every one of them would open the folder
    that *contains* posters/ rather than posters/ itself.

    The folder is created if it is missing, because `maptoposter-ui` may never
    have exported anything and §2.7's Open has to work anyway; write_poster
    creates the same directory the same way. POSTERS_DIR is read here rather
    than captured, like every other use of it in this module.
    """
    directory = Path(POSTERS_DIR)
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError:
        # Same judgement as check=False below: a folder that will not be created
        # is not something the user can act on, and there is nothing else for
        # this request to report.
        pass
    if sys.platform == "darwin":
        subprocess.run(["open", str(directory)], check=False)
    elif os.name == "nt":
        subprocess.run(["explorer", str(directory)], check=False)
    else:
        subprocess.run(["xdg-open", str(directory)], check=False)


def clear_caches() -> dict:
    """
    Delete what this app put in the cache: its pickles and the responses (§2.7).

    Deliberately not "empty the cache folder". $CACHE_DIR can point anywhere
    the user likes and the default sits in a checkout, so a blanket sweep here
    is a button that deletes whatever else happens to live in that directory --
    catalog.cache_files is the one definition of what is ours, shared with the
    size the panel shows so the two can never disagree.

    A file that will not delete is skipped rather than raising: the button
    reports what it actually freed, and one locked file must not leave the rest
    of the cache in place.
    """
    removed = freed = 0
    for path in catalog.cache_files():
        try:
            size = path.stat().st_size
            path.unlink()
        except OSError:
            continue
        removed += 1
        freed += size
    return {"removed": removed, "freed_bytes": freed}
