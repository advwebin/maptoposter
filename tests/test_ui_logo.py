"""Logo validation and upload. Pure bytes in, pure verdicts out."""

import glob
import io
import os
import tempfile

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from ui import logo as logo_module
from ui import server as server_module
from ui.logo import MAX_LOGO_BYTES, MAX_LOGO_SIDE, discard, oversize_error, validate_logo
from ui.server import create_app
from ui.session import get_session
from ui.settings import DEFAULT_SETTINGS

# TrustedHostMiddleware rejects TestClient's default "testserver" Host.
BASE_URL = "http://127.0.0.1"


def _png_bytes(width=200, height=100):
    buffer = io.BytesIO()
    Image.new("RGBA", (width, height), (255, 0, 0, 128)).save(buffer, format="PNG")
    return buffer.getvalue()


def _jpeg_bytes(width=200, height=100):
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (255, 0, 0)).save(buffer, format="JPEG")
    return buffer.getvalue()


@pytest.fixture
def validate():
    """validate_logo, with every temp file it accepts cleaned up afterwards."""
    accepted = []

    def call(filename, blob, **kwargs):
        upload, error = validate_logo(filename, blob, **kwargs)
        accepted.append(upload)
        return upload, error

    yield call
    for upload in accepted:
        discard(upload)


# -- verdicts (§4.5) -----------------------------------------------------


def test_png_is_accepted_with_no_notices(validate):
    upload, error = validate("mark.png", _png_bytes())
    assert error is None
    assert upload.fmt == "PNG" and (upload.width, upload.height) == (200, 100)
    assert upload.notices == []


def test_jpeg_is_accepted_with_the_transparency_hint(validate):
    upload, error = validate("mark.jpg", _jpeg_bytes())
    assert error is None
    assert upload.notices[0]["body"].startswith("JPEGs have no transparency")


def test_unsupported_extension_names_the_file(validate):
    upload, error = validate("logo.svg", b"<svg/>")
    assert upload is None
    assert error["title"] == "PNG or JPEG only."
    assert error["body"] == "`logo.svg` isn't supported yet."
    assert error["field"] == "logo" and error["recoverable"] is False


def test_a_png_extension_over_other_bytes_is_still_wrong_type(validate):
    """The extension is a claim; the decoder is the authority."""
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8)).save(buffer, format="GIF")
    upload, error = validate("mark.png", buffer.getvalue())
    assert upload is None
    assert error["kind"] == "wrong_type"


def test_unreadable_bytes_are_rejected(validate):
    upload, error = validate("mark.png", b"not an image")
    assert upload is None
    assert error["title"] == "Can't read that file."


def test_truncated_bytes_are_rejected(validate):
    """The header parses; there is no image behind it."""
    blob = _png_bytes()
    upload, error = validate("mark.png", blob[:len(blob) // 2])
    assert upload is None
    assert error["kind"] == "unreadable"


def test_enormous_dimensions_are_flagged_but_recoverable(validate):
    blob = _png_bytes(MAX_LOGO_SIDE + 1, 10)
    upload, error = validate("huge.png", blob)
    assert upload is None
    assert error["title"] == "That's a very large image."
    assert error["recoverable"] is True


def test_force_accepts_an_enormous_image(validate):
    blob = _png_bytes(MAX_LOGO_SIDE + 1, 10)
    upload, error = validate("huge.png", blob, force=True)
    assert error is None and upload is not None


def test_an_oversize_file_is_flagged_on_bytes_alone(validate, monkeypatch):
    """A modest-sized image can still be a 20 MB file."""
    monkeypatch.setattr(logo_module, "MAX_LOGO_BYTES", 32)
    upload, error = validate("mark.png", _png_bytes())
    assert upload is None and error["kind"] == "huge"
    upload, error = validate("mark.png", _png_bytes(), force=True)
    assert error is None and upload is not None


def test_force_does_not_excuse_a_file_the_renderer_cannot_open(validate):
    """"Use it anyway" is the size warning's escape hatch, not every check's."""
    assert validate("mark.png", b"not an image", force=True)[1]["kind"] == "unreadable"
    assert validate("logo.svg", b"<svg/>", force=True)[1]["kind"] == "wrong_type"


# -- the temp file -------------------------------------------------------


def test_the_stored_file_holds_exactly_the_uploaded_bytes(validate):
    blob = _png_bytes()
    upload, _ = validate("mark.png", blob)
    with open(upload.path, "rb") as handle:
        assert handle.read() == blob
    # The bytes are renamed into place, so no half-written file is left behind.
    assert not os.path.exists(upload.path + ".part")


def test_the_temp_path_is_never_built_from_the_uploaded_name(validate):
    """Path confinement: the filename is display text, never a location."""
    upload, _ = validate("../../../etc/pwned.png", _png_bytes())
    name = os.path.basename(upload.path)
    assert "pwned" not in name and name.endswith(".png")
    assert name.startswith(logo_module.TEMP_PREFIX)
    assert os.path.dirname(upload.path) == tempfile.gettempdir()


def test_a_path_like_filename_is_shown_as_its_base_name(validate):
    upload, _ = validate("C:\\Users\\me\\marque.png", _png_bytes())
    assert upload.filename == "marque.png"


def test_a_very_long_name_keeps_its_extension(validate):
    """The cap is on how much name is shown, not on which file is accepted."""
    upload, error = validate("x" * 121 + ".png", _png_bytes())
    assert error is None
    assert upload.filename.endswith(".png")
    assert len(upload.filename) <= logo_module.MAX_NAME_CHARS


def test_a_very_long_name_with_no_real_extension_is_still_wrong_type(validate):
    upload, error = validate("x" * 200, _png_bytes())
    assert upload is None and error["kind"] == "wrong_type"
    assert len(error["body"]) < 200


def test_a_control_character_never_reaches_the_message(validate):
    upload, error = validate("bad\r\nname\x00.svg", b"<svg/>")
    assert upload is None
    assert error["body"] == "`badname.svg` isn't supported yet."


def test_jpeg_bytes_under_a_png_name_are_taken_as_jpeg(validate):
    """The notice follows the decoder, not the extension: the pixels are opaque
    either way, and the stored file is named after what it really is."""
    upload, error = validate("mark.png", _jpeg_bytes())
    assert error is None and upload.fmt == "JPEG"
    assert upload.notices[0]["body"].startswith("JPEGs have no transparency")
    assert upload.path.endswith(".jpg")


def test_a_failed_write_leaves_nothing_behind(monkeypatch):
    """A MemoryError mid-write must not leave the reserved name lying around."""
    def boom(*args, **kwargs):
        raise MemoryError("out of memory")

    pattern = os.path.join(tempfile.gettempdir(), logo_module.TEMP_PREFIX + "*")
    before = set(glob.glob(pattern))
    monkeypatch.setattr(logo_module.os, "replace", boom)
    with pytest.raises(MemoryError):
        validate_logo("mark.png", _png_bytes())
    assert set(glob.glob(pattern)) == before


def test_discard_is_safe_to_call_twice(validate):
    upload, _ = validate("mark.png", _png_bytes())
    discard(upload)
    discard(upload)
    discard(None)
    assert not os.path.exists(upload.path)


# -- the session ---------------------------------------------------------


def test_replacing_an_upload_deletes_the_one_it_displaced(validate):
    from ui.session import StudioSession

    session = StudioSession()
    try:
        first, _ = validate("a.png", _png_bytes())
        second, _ = validate("b.png", _png_bytes())
        session.set_logo(first)
        session.set_logo(second)
        assert not os.path.exists(first.path)
        assert session.logo_summary() == {"filename": "b.png", "width": 200,
                                          "height": 100, "format": "PNG"}
        session.set_logo(None)
        assert session.logo_summary() is None
        assert not os.path.exists(second.path)
    finally:
        session.renders.close()


# -- the endpoints -------------------------------------------------------


def test_upload_endpoint_stores_the_file_and_reports_it():
    app = create_app()
    with TestClient(app, base_url=BASE_URL) as client:
        response = client.post("/api/logo",
                               files={"file": ("mark.png", _png_bytes(), "image/png")})
        payload = response.json()
        session = get_session(app)
        assert response.status_code == 200
        assert payload["logo"]["filename"] == "mark.png"
        assert payload["notices"] == []
        assert session.logo is not None
        stored = session.logo.path
        assert client.delete("/api/logo").json()["logo"] is None
        assert session.logo is None
    assert not os.path.exists(stored), "removing a logo deletes its temp file"


def test_upload_endpoint_returns_the_jpeg_notice():
    with TestClient(create_app(), base_url=BASE_URL) as client:
        response = client.post("/api/logo",
                               files={"file": ("mark.jpg", _jpeg_bytes(),
                                               "image/jpeg")})
    assert response.json()["logo"]["format"] == "JPEG"
    assert response.json()["notices"][0]["body"].startswith("JPEGs have no")


def test_upload_endpoint_rejects_a_bad_file_with_the_spec_message():
    with TestClient(create_app(), base_url=BASE_URL) as client:
        response = client.post("/api/logo",
                               files={"file": ("logo.svg", b"<svg/>",
                                               "image/svg+xml")})
    assert response.status_code == 400
    assert response.json()["title"] == "PNG or JPEG only."


def test_upload_endpoint_takes_the_use_it_anyway_path():
    blob = _png_bytes(MAX_LOGO_SIDE + 1, 10)
    app = create_app()
    with TestClient(app, base_url=BASE_URL) as client:
        warned = client.post("/api/logo",
                             files={"file": ("huge.png", blob, "image/png")})
        forced = client.post("/api/logo",
                             files={"file": ("huge.png", blob, "image/png")},
                             data={"force": "true"})
        assert get_session(app).logo is not None
    assert (warned.status_code, warned.json()["recoverable"]) == (400, True)
    assert forced.status_code == 200


def test_an_upload_that_declares_more_than_the_cap_is_refused_before_it_is_read():
    """
    The cap is answered off Content-Length, so 200 MB never becomes 200 MB of
    Python bytes with a copy of it in the probe.

    Same envelope as the post-read verdict, down to the recoverable flag -- the
    panel offers "Use it anyway" on both or the button is a dead end on one.
    """
    with TestClient(create_app(), base_url=BASE_URL) as client:
        response = client.post("/api/logo",
                               files={"file": ("mark.png", _png_bytes(), "image/png")},
                               headers={"content-length": str(MAX_LOGO_BYTES + 1)})
    assert response.status_code == 400
    assert response.json() == oversize_error()


def test_the_declared_length_never_reaches_the_reader(monkeypatch):
    """The refusal is what makes it cheap: nothing measures a blob it never read."""
    seen = []
    monkeypatch.setattr(server_module, "validate_logo",
                        lambda *args, **kwargs: (seen.append(args), (None, None))[1])
    with TestClient(create_app(), base_url=BASE_URL) as client:
        response = client.post("/api/logo",
                               files={"file": ("mark.png", _png_bytes(), "image/png")},
                               headers={"content-length": str(MAX_LOGO_BYTES + 1)})
    assert response.status_code == 400
    assert seen == []


def test_a_declared_length_over_the_cap_still_yields_to_use_it_anyway():
    """The guard is on the one verdict that has a way out, so it honours it."""
    app = create_app()
    with TestClient(app, base_url=BASE_URL) as client:
        response = client.post("/api/logo",
                               files={"file": ("mark.png", _png_bytes(), "image/png")},
                               data={"force": "true"},
                               headers={"content-length": str(MAX_LOGO_BYTES + 1)})
        assert get_session(app).logo is not None
    assert response.status_code == 200


def test_a_content_length_that_lies_is_still_caught_after_the_read(monkeypatch):
    """
    The header is a hint, not the check.

    ui.logo's cap is the one that measures the bytes that actually arrived, and
    a request that under-declares itself has to reach exactly the same verdict.
    """
    monkeypatch.setattr(logo_module, "MAX_LOGO_BYTES", 32)
    with TestClient(create_app(), base_url=BASE_URL) as client:
        response = client.post("/api/logo",
                               files={"file": ("mark.png", _png_bytes(), "image/png")},
                               headers={"content-length": "1"})
    assert response.status_code == 400
    assert response.json()["kind"] == "huge"
    assert response.json()["recoverable"] is True


def test_replacing_a_logo_deletes_the_previous_temp_file():
    app = create_app()
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/logo", files={"file": ("a.png", _png_bytes(), "image/png")})
        first = get_session(app).logo.path
        client.post("/api/logo", files={"file": ("b.png", _png_bytes(), "image/png")})
        second = get_session(app).logo.path
    assert first != second
    assert not os.path.exists(first)
    # Shutdown owns the last one: temp files must not outlive the process.
    assert not os.path.exists(second)


def test_a_temp_file_the_server_cannot_write_answers_the_error_envelope(monkeypatch):
    """A full disk is not a bad file: it still answers JSON, not a text 500."""
    def boom(*args, **kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(logo_module, "_store", boom)
    app = create_app()
    with TestClient(app, base_url=BASE_URL) as client:
        response = client.post("/api/logo",
                               files={"file": ("mark.png", _png_bytes(),
                                               "image/png")})
        assert get_session(app).logo is None
    assert response.status_code == 500
    assert response.json()["title"] == "Couldn't save the logo."
    assert "No space left" in response.json()["body"]


# -- surviving a reload (§2.5) -------------------------------------------


def test_the_settings_echo_describes_the_installed_logo():
    """
    The session outlives the tab. Without this the four §2.5 controls are only
    ever revealed by the upload response, so a reloaded page shows an empty drop
    zone while the poster it is looking at plainly has the logo on it.
    """
    with TestClient(create_app(), base_url=BASE_URL) as client:
        before = client.post("/api/settings", json=DEFAULT_SETTINGS).json()
        client.post("/api/logo", files={"file": ("mark.jpg", _jpeg_bytes(),
                                                 "image/jpeg")})
        after = client.post("/api/settings", json=DEFAULT_SETTINGS).json()
        removed = client.delete("/api/logo") and client.post(
            "/api/settings", json=DEFAULT_SETTINGS).json()
    assert before["logo"] is None and before["logo_notices"] == []
    assert after["logo"] == {"filename": "mark.jpg", "width": 200, "height": 100,
                             "format": "JPEG"}
    # §4.5's notice is about the file that is still on the poster, so it comes
    # back with it rather than living only in the upload response.
    assert after["logo_notices"][0]["body"].startswith("JPEGs have no transparency")
    assert removed["logo"] is None and removed["logo_notices"] == []


def test_the_stored_logo_is_fetchable_for_a_panel_that_did_not_upload_it():
    """A reloaded page has no File to make an object URL from (§2.5's chip)."""
    blob = _png_bytes()
    with TestClient(create_app(), base_url=BASE_URL) as client:
        assert client.get("/api/logo").status_code == 404
        client.post("/api/logo", files={"file": ("mark.png", blob, "image/png")})
        response = client.get("/api/logo")
        assert response.status_code == 200
        assert response.content == blob
        assert response.headers["content-type"].startswith("image/png")
        # The URL stands for whatever logo is installed now: a cached copy would
        # show the previous one beside the new one's name.
        assert response.headers["cache-control"] == "no-store"
        client.delete("/api/logo")
        assert client.get("/api/logo").status_code == 404


def test_the_served_logo_follows_the_decoder_not_the_extension():
    with TestClient(create_app(), base_url=BASE_URL) as client:
        client.post("/api/logo", files={"file": ("mark.png", _jpeg_bytes(),
                                                 "image/png")})
        assert client.get("/api/logo").headers["content-type"].startswith("image/jpeg")


# -- cross-origin writes (§ not in the spec; found reviewing this endpoint) --


def test_a_cross_site_write_is_refused():
    """multipart/form-data is CORS-safelisted: any page on the web can POST here."""
    with TestClient(create_app(), base_url=BASE_URL) as client:
        response = client.post("/api/logo",
                               files={"file": ("mark.png", _png_bytes(),
                                               "image/png")},
                               headers={"Sec-Fetch-Site": "cross-site"})
    assert response.status_code == 403
    assert response.json()["kind"] == "cross_origin"


def test_the_guard_covers_every_write_endpoint():
    with TestClient(create_app(), base_url=BASE_URL) as client:
        assert client.delete("/api/logo",
                             headers={"Sec-Fetch-Site": "same-site"}
                             ).status_code == 403
        assert client.post("/api/settings", json={},
                           headers={"Sec-Fetch-Site": "cross-site"}
                           ).status_code == 403


def test_the_studio_page_itself_is_not_refused():
    app = create_app()
    with TestClient(app, base_url=BASE_URL) as client:
        same = client.post("/api/logo",
                           files={"file": ("mark.png", _png_bytes(), "image/png")},
                           headers={"Sec-Fetch-Site": "same-origin"})
        # Typing the URL in the address bar sends "none".
        typed = client.get("/api/bootstrap", headers={"Sec-Fetch-Site": "none"})
        # A read is left alone: the same-origin policy already stops the
        # attacker's page reading the answer, and blocking it would break curl.
        read = client.get("/api/bootstrap", headers={"Sec-Fetch-Site": "cross-site"})
    assert (same.status_code, typed.status_code, read.status_code) == (200, 200, 200)


def test_a_client_that_sends_no_fetch_metadata_is_allowed():
    """curl, TestClient, and every other non-browser caller."""
    with TestClient(create_app(), base_url=BASE_URL) as client:
        assert client.post("/api/settings", json={}).status_code == 200


def test_the_uploaded_logo_reaches_the_render_options():
    app = create_app()
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/logo", files={"file": ("mark.png", _png_bytes(), "image/png")})
        session = get_session(app)
        assert session.render_options(preview=True).logo.path == session.logo.path


def test_the_stored_file_is_one_the_renderer_can_actually_open():
    """The whole point of the temp file: layout.place_logo does Image.open(path)."""
    app = create_app()
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json={**DEFAULT_SETTINGS, "preset": "a4",
                                           "logo_position": "top-left"})
        client.post("/api/logo", files={"file": ("mark.png", _png_bytes(), "image/png")})
        assert oct(os.stat(get_session(app).logo.path).st_mode)[-3:] == "600"
        assert client.post("/api/preview").status_code == 200
