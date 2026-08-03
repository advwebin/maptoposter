"""
Logo upload validation (§4.5).

layout.place_logo takes a path, so accepted bytes land in a temp file the
session owns. Nothing here ever builds that path out of the uploaded name: the
filename is display text for one message and one panel label, and a browser
will happily send `../../.ssh/id_rsa.png` for it.
"""

import io
import os
import re
import tempfile
from dataclasses import dataclass, field

from PIL import Image

from ui import copy

MAX_LOGO_BYTES = 20 * 1024 * 1024
MAX_LOGO_SIDE = 8000
ALLOWED_SUFFIXES = (".png", ".jpg", ".jpeg")

# The decoder's verdict, not the extension's claim -- the two disagree often
# enough (a JPEG saved as .png) that the stored file is named after this.
SUFFIX_BY_FORMAT = {"PNG": ".png", "JPEG": ".jpg"}

# What GET /api/logo answers with. Keyed off the same verdict for the same
# reason: a JPEG uploaded as .png is served as the JPEG it is, not as the PNG
# its name claimed.
MEDIA_TYPE_BY_FORMAT = {"PNG": "image/png", "JPEG": "image/jpeg"}

TEMP_PREFIX = "maptoposter_logo_"

# A name long enough to fill the panel, or one carrying a control character,
# is a display problem rather than an attack -- but both arrive by the same
# route and both are cheaper to cut here than to defend against downstream.
MAX_NAME_CHARS = 120
# Longest allowed extension is ".jpeg"; anything past this is a dot in a long
# name rather than a suffix, and is not worth keeping over actual name.
MAX_SUFFIX_CHARS = 16
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


@dataclass(frozen=True)
class LogoUpload:
    """An accepted logo: the temp file, and what to say about it."""

    path: str
    filename: str
    width: int
    height: int
    fmt: str
    notices: list[dict] = field(default_factory=list)


def display_name(filename: str) -> str:
    """
    The uploaded name, reduced to something safe to echo and to store.

    §4.5 puts this straight into a message, so anything path-like is cut to its
    last component: a name must never read as a location. Both separators are
    stripped regardless of platform, because the browser sends whatever the
    user's OS gave it and the server may not be running the same one.

    The length cap takes it out of the middle rather than the end, because
    validate_logo reads the extension off this result: truncating the tail
    would turn a 200-character PNG into a file with no suffix at all and
    reject it as the wrong type.
    """
    name = _CONTROL.sub("", filename).replace("\\", "/").rsplit("/", 1)[-1].strip()
    if len(name) > MAX_NAME_CHARS:
        stem, suffix = os.path.splitext(name)
        if len(suffix) > MAX_SUFFIX_CHARS:
            stem, suffix = name, ""
        name = stem[:MAX_NAME_CHARS - len(suffix)] + suffix
    return name or "logo"


def _error(message: dict, *, kind: str, recoverable: bool = False, **values) -> dict:
    return {"field": "logo", "kind": kind, "recoverable": recoverable,
            **copy.formatted(message, **values)}


def oversize_error() -> dict:
    """
    §4.5's very-large-image verdict, for a caller that already knows the size.

    One definition, two callers: validate_logo reaches it by measuring the blob,
    and POST /api/logo answers it off Content-Length before reading one. Two
    spellings of this envelope would be two chances for the panel's "Use it
    anyway" branch to be offered by one of them and not the other.
    """
    return _error(copy.LOGO_HUGE, kind="huge", recoverable=True)


def _probe(blob: bytes) -> tuple[int, int, str] | None:
    """
    (width, height, format) from the header, or None if it isn't an image.

    The size comes out of the header without decoding a pixel, which is what
    lets the very-large-image check answer before anything expensive happens --
    a 12000x12000 PNG can be a few hundred KB on the wire and half a gigabyte
    decoded. (Past 2 x Image.MAX_IMAGE_PIXELS -- 178,956,970 px, about 13,377
    square -- Pillow refuses to open it at all, and that lands as "unreadable".)
    verify() invalidates the Image it is called on, so the accept path re-opens
    rather than reusing this one.
    """
    try:
        probe = Image.open(io.BytesIO(blob))
        try:
            width, height = probe.size
            fmt = (probe.format or "").upper()
            probe.verify()
        finally:
            probe.close()
    except Exception:
        return None
    return width, height, fmt


def _decodes(blob: bytes) -> bool:
    """Whether the pixels are really there. verify() is a header check only:
    it is a no-op for JPEG, and a truncated one only fails on a full decode."""
    try:
        with Image.open(io.BytesIO(blob)) as image:
            image.load()
    except Exception:
        return False
    return True


def _store(blob: bytes, suffix: str) -> str:
    """
    Write the bytes to a private temp file and return its path.

    Written under a `.part` sibling and renamed into place, so the path the
    session hands to the renderer never names a half-written file: an upload
    can land while a preview is already rendering, and a truncated PNG at a
    path that exists fails in a much less obvious way than one that doesn't.
    os.replace is atomic, and both names are in the same directory.

    mkstemp goes first because it is what makes the final name unique -- with
    only the `.part` name reserved, a later upload could draw a stem whose
    final name is this one, and quietly rename itself over a logo in use. Both
    files are 0600: the system temp dir is world-readable, and this is the
    user's artwork.
    """
    descriptor, final = tempfile.mkstemp(prefix=TEMP_PREFIX, suffix=suffix)
    os.close(descriptor)
    partial = final + ".part"
    try:
        with os.fdopen(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                               0o600), "wb") as handle:
            handle.write(blob)
        os.replace(partial, final)
    except BaseException:
        # Out of space or a read-only temp dir: neither is something the user's
        # file caused, so this is not turned into one of §4.5's verdicts --
        # "try exporting it again as a PNG" would send them to fix a fine file.
        # BaseException rather than OSError because both names are already on
        # disk by here: a MemoryError on a 20 MB write, or a KeyboardInterrupt,
        # would otherwise leave the reserved file behind for good.
        _unlink(partial)
        _unlink(final)
        raise
    return final


def _unlink(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


def validate_logo(filename: str, blob: bytes, *, force: bool = False
                  ) -> tuple[LogoUpload | None, dict | None]:
    """
    (upload, error) -- exactly one is None.

    `force` is the "Use it anyway" branch of the very-large-image warning; it
    does not bypass the type or readability checks, because those produce files
    the renderer genuinely cannot open.

    The order is deliberate: the cheapest and most specific verdict first, so a
    20 MB SVG is named as an SVG rather than as a large file, and a 20 MB blob
    of noise is named as unreadable rather than offered a "use it anyway" that
    could only fail later inside the renderer.
    """
    name = display_name(filename)
    if os.path.splitext(name)[1].lower() not in ALLOWED_SUFFIXES:
        return None, _error(copy.LOGO_WRONG_TYPE, kind="wrong_type", filename=name)

    probed = _probe(blob)
    if probed is None:
        return None, _error(copy.LOGO_UNREADABLE, kind="unreadable")
    width, height, fmt = probed
    if fmt not in SUFFIX_BY_FORMAT:
        return None, _error(copy.LOGO_WRONG_TYPE, kind="wrong_type", filename=name)

    oversized = len(blob) > MAX_LOGO_BYTES or max(width, height) > MAX_LOGO_SIDE
    if oversized and not force:
        return None, oversize_error()

    if not _decodes(blob):
        return None, _error(copy.LOGO_UNREADABLE, kind="unreadable")

    notices: list[dict] = []
    if fmt == "JPEG":
        # layout.place_logo does Image.open(...).convert("RGBA"), which on a
        # JPEG yields fully opaque pixels -- the logo sits on a rectangle.
        notices.append(copy.formatted(copy.JPEG_LOGO))

    path = _store(blob, SUFFIX_BY_FORMAT[fmt])
    return LogoUpload(path=path, filename=name, width=width, height=height,
                      fmt=fmt, notices=notices), None


def discard(upload: LogoUpload | None) -> None:
    """Delete an upload's temp file. Safe to call twice, and on None."""
    if upload is None:
        return
    _unlink(upload.path)
