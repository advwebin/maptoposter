"""
Every user-facing string the server returns, verbatim from UX spec §5.

Messages are {"title", "body"} pairs because the spec bolds the leading
sentence. Do not paraphrase, do not add exclamation marks, do not add "Please".
"""


class _Blanks(dict):
    """A mapping whose missing keys render empty instead of raising."""

    def __missing__(self, key):
        return ""


def formatted(message: dict, **fields) -> dict:
    """
    Fill a message template's placeholders, returning a fresh dict.

    A field the caller did not supply renders empty rather than raising. Every
    one of these builders sits on an error path, and a KeyError here would turn
    a handled failure into an unhandled one: a gap in a sentence is something
    the user can still act on, a 500 raised inside the 500 handler is not.
    """
    return {key: value.format_map(_Blanks(fields)) for key, value in message.items()}


GEOCODE_FAIL = {
    "title": 'Couldn\'t find "{query}".',
    "body": "Check the spelling, or try the country's usual English name.",
}
OFFLINE = {
    "title": "No internet connection.",
    "body": "maptoposter needs to download map data from OpenStreetMap.",
}
THROTTLED = {
    "title": "OpenStreetMap is throttling this connection.",
    "body": "Wait a minute and try again — loading several cities back-to-back "
            "triggers this.",
}
FETCH_GENERIC = {
    "title": "Couldn't download the map data.",
    "body": "Something went wrong between here and OpenStreetMap.",
}
FETCH_ERROR_BY_KIND = {
    "offline": OFFLINE,
    "throttled": THROTTLED,
    "generic": FETCH_GENERIC,
}
PARTIAL_LAYERS = {
    "title": "Loaded — but water and parks didn't come back.",
    "body": "The map is drawn without them.",
}
LOGO_UNREADABLE = {
    "title": "Can't read that file.",
    "body": "maptoposter takes PNG and JPEG. Try exporting it again as a PNG.",
}
LOGO_WRONG_TYPE = {
    "title": "PNG or JPEG only.",
    "body": "`{filename}` isn't supported yet.",
}
LOGO_HUGE = {
    "title": "That's a very large image.",
    "body": "It'll work, but it'll slow every re-render.",
}
# Not in §5: the spec has no wording for the server failing to write its own
# temp file. A full disk or a read-only temp dir is not something the user's
# file caused, so none of the three verdicts above fits -- "try exporting it
# again as a PNG" would send them to fix a file that is fine. The body carries
# the errno text, which is the only actionable thing there is to say.
LOGO_STORE_FAIL = {"title": "Couldn't save the logo.", "body": "{detail}"}
# Not in §5: nobody using Studio should ever see this. It is the answer to
# another site's page posting into the Studio server through the user's
# browser -- see ui.server.WriteGuard.
CROSS_ORIGIN = {
    "title": "Blocked a request from another site.",
    "body": "Studio only accepts changes from its own page.",
}
JPEG_LOGO = {
    "title": "",
    "body": "JPEGs have no transparency — the logo will sit on a solid rectangle. "
            "Export a PNG for a clean edge.",
}
OVER_PIXEL_CAP = {"title": "Maximum is 12,000 px per side.", "body": ""}
OVER_INCH_CAP = {"title": "Maximum 20 in.", "body": ""}
BAD_DPI = {"title": "DPI must be at least 1.", "body": ""}
OVER_COMPUTED_CAP = {
    "title": "{inches:g} in at {dpi} DPI is {pixels} px — over the {cap} px limit.",
    "body": "",
}
# Not in §5: the spec's controls cannot produce a zero, but a hand-edited request can.
PIXELS_POSITIVE = {"title": "Width and height must be at least 1 px.", "body": ""}
# Not in §5, and needed: §2.1's coordinate fields accept decimal or DMS, so they
# are the only free-text fields in the app that can be wrong in a way the user
# has to fix. Without these, an unparseable latitude reaches lat_lon_parser
# inside the load job and comes back as "Couldn't find Lisbon, Portugal"
# attached to the Country field -- an error message pointing at the one field
# that had nothing to do with it. The bodies repeat §5's own placeholders so the
# accepted formats are stated where the mistake was made.
BAD_LATITUDE = {
    "title": "That isn't a latitude.",
    "body": "Use 38.7077 or 38°42'27\"N.",
}
BAD_LONGITUDE = {
    "title": "That isn't a longitude.",
    "body": "Use -9.1366 or 9°08'12\"W.",
}
LATITUDE_RANGE = {"title": "Latitude must be between -90 and 90.", "body": ""}
LONGITUDE_RANGE = {"title": "Longitude must be between -180 and 180.", "body": ""}
FONT_NOT_FOUND = {
    "title": "",
    "body": 'Couldn\'t find "{family}" on Google Fonts — using Roboto.',
}
EXPORT_WRITE_FAIL = {
    "title": "Couldn't save the file.",
    "body": "Check that `posters/` exists and is writable.",
}
# Not in §5: the spec never contemplated Clear cache being pressed while an
# export is running. Clearing drops the session's fetched data (see
# StudioSession.forget_loaded) and export_poster reads that data on the render
# worker, minutes after the click -- so a clear that went through would answer
# 200 and leave the user with a real filename holding a poster with no map on
# it. Refused rather than queued: an export finishes, and a clear that landed
# the moment the user stopped watching is the same silent surprise.
CACHE_BUSY = {
    "title": "An export is still running.",
    "body": "Clearing the cache now would empty the poster it's drawing. "
            "Try again when it's finished.",
}
# Not in §5: the render queue only refuses work while the server is shutting
# down. An export is never superseded, so this is the one way it can end
# without either a file or a failure -- and it has to say so rather than answer
# an empty success.
EXPORT_CANCELLED = {
    "title": "Studio is shutting down.",
    "body": "The export didn't run — nothing was written.",
}
# Not in §5: the spec has no wording for matplotlib itself failing, which is
# either a bug or an unreadable font/logo file. The body carries the exception
# text -- there is nothing more useful to say and nothing for the user to fix.
RENDER_FAIL = {"title": "Couldn't draw the poster.", "body": "{detail}"}
LARGE_AREA = {
    "title": "Large area.",
    "body": "Switching to Driving roads loads several times faster and still reads "
            "as a city.",
}
# Not in §5: the spec's Area control stopped at the slider's 30 km, so nothing
# there contemplated a number typed past it. LARGE_AREA does not cover this --
# it offers a fix (switch to Driving roads) for a download that is merely big,
# and above 30 km the honest thing to say is how long it will take and that
# Overpass may not do it at all. An advisory rather than a nudge: there is no
# one-tap remedy, and the user asking for 50 km has said what they want.
HUGE_AREA = {
    "title": "Beyond the slider's range.",
    "body": "Above 30 km the download is far larger — expect minutes rather than "
            "seconds, and OpenStreetMap may refuse the request outright.",
}
VECTOR_SIZE = {
    "title": "",
    "body": "Heads up — this city has {edges} road segments. A vector file will be "
            "large (tens of MB) and slow to open in some apps.",
}
STALE_MAP = {
    "title": "",
    "body": "Showing {city} at {distance} km. Your changes need a new download.",
}
CANCELLED = {
    "title": "Stopped waiting.",
    "body": "The download is finishing in the background — it'll be ready next time "
            "you load {city}.",
}
# Documented deviation from §3.5/§5, which both say "bottom centre".
# layout.LOGO_POSITIONS has no bottom-center anchor, so session.FALLBACK_ANCHOR
# is "bottom-left" -- the closest thing the pipeline can actually express. A
# notice that names a place the logo did not go is worse than a corrected one:
# the whole point of this sentence is to tell the user where to look for it.
LOGO_ANCHOR_MOVED = {
    "title": "",
    "body": 'Moved to bottom left — "Above title" needs the title at the bottom.',
}

# §2.1 -- upper bound (exclusive) -> caption. None means "everything above".
DISTANCE_ZONES = (
    (4000, "Just the historic core"),
    (7000, "Small or dense city — Venice, Amsterdam centre"),
    (13000, "Medium city, focused downtown — Paris, Barcelona"),
    (21000, "Whole metro area — Tokyo, Mumbai"),
    (None, "Very large area — expect a slow first load"),
)
