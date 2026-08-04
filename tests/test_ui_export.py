"""Export, download confinement, reveal and cache clearing. Nothing here fetches."""

import inspect
import os
import re
import sys
import tempfile
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import create_map_poster
import osm_fetch
from render import FetchedData
from ui import catalog as catalog_module
from ui import copy
from ui import export as export_module
from ui import session as session_module
from ui.renderqueue import RenderQueue
from ui.server import create_app
from ui.session import get_session
from ui.settings import DEFAULT_SETTINGS

# TrustedHostMiddleware rejects TestClient's default "testserver" Host.
BASE_URL = "http://127.0.0.1"

# A 2x3 in poster at 50 DPI: a real render of the placeholder frame, small
# enough that a dozen of them cost less than one preview at print resolution.
VENICE = {**DEFAULT_SETTINGS, "city": "Venice", "country": "Italy",
          "distance": 2000, "preset": None, "width_in": 2, "height_in": 3, "dpi": 50}

CLI_SHAPE = re.compile(r"venice_terracotta_\d{8}_\d{6}(?:_\d+)?\.png")


@pytest.fixture
def posters_dir(tmp_path, monkeypatch):
    """
    An output folder that is not the repo's, wired the way the server reads it.

    POSTERS_DIR is looked up on every export rather than captured at import, so
    patching the module attribute is all a test has to do -- and it is the only
    way to keep a test suite that renders real posters out of the repo tree.
    """
    directory = tmp_path / "posters"
    directory.mkdir()
    monkeypatch.setattr(export_module, "POSTERS_DIR", directory)
    return directory


@pytest.fixture
def cache_dirs(tmp_path, monkeypatch):
    """
    Both cache roots, pointed somewhere disposable.

    Patched on ui.catalog, which owns the one definition of what belongs to
    this app -- the size the panel shows and the files the button deletes are
    the same list. The developer's real cache is several hundred megabytes of
    pickles that no test may either read or delete.
    """
    pickles = tmp_path / "cache"
    pickles.mkdir()
    monkeypatch.setattr(catalog_module, "CACHE_DIR", pickles)
    monkeypatch.setattr(catalog_module, "RESPONSE_CACHE_DIR", pickles / "osmnx")
    return pickles


def _export(client, settings=None):
    """Apply settings and export, the way the panel does."""
    client.post("/api/settings", json=settings if settings is not None else VENICE)
    return client.post("/api/export")


def _spy_save(monkeypatch, calls):
    """Record every save_figure call -- and what the folder looked like during it."""
    real = export_module.save_figure

    def watching(fig, target, size, fmt, **kwargs):
        folder = Path(target).parent
        calls.append({"target": Path(target), "size": size, "fmt": fmt,
                      "kwargs": kwargs,
                      "during": sorted(p.name for p in folder.iterdir())})
        return real(fig, target, size, fmt, **kwargs)

    monkeypatch.setattr(export_module, "save_figure", watching)


# -- the file it writes ---------------------------------------------------


def test_export_writes_a_cli_shaped_filename(posters_dir):
    with TestClient(create_app(), base_url=BASE_URL) as client:
        payload = _export(client).json()
    assert CLI_SHAPE.fullmatch(payload["filename"])
    assert "_preview" not in payload["filename"]
    assert payload["bytes"] > 0
    assert payload["format"] == "png"
    assert os.path.isfile(payload["path"])
    assert Path(payload["path"]).parent == posters_dir.resolve()


def test_export_uses_the_selected_vector_format(posters_dir):
    with TestClient(create_app(), base_url=BASE_URL) as client:
        payload = _export(client, {**VENICE, "format": "svg"}).json()
    assert payload["filename"].endswith(".svg")
    assert payload["format"] == "svg"
    assert (posters_dir / payload["filename"]).read_bytes().lstrip()[:5] == b"<?xml"


def test_export_lands_in_the_chosen_folder_whatever_the_cwd_is(posters_dir, tmp_path,
                                                               monkeypatch):
    """`maptoposter-ui` is a console script: the cwd is wherever the user stood."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    with TestClient(create_app(), base_url=BASE_URL) as client:
        payload = _export(client).json()
    assert Path(payload["path"]).parent == posters_dir.resolve()
    assert list(elsewhere.iterdir()) == []          # no stray posters/ beside them


def test_export_renders_fresh_at_full_resolution(posters_dir, monkeypatch):
    """An export is never the preview upscaled: no preview DPI, no exact pixels."""
    calls = []
    _spy_save(monkeypatch, calls)
    with TestClient(create_app(), base_url=BASE_URL) as client:
        _export(client)
    assert len(calls) == 1
    assert calls[0]["size"].dpi == 50
    assert calls[0]["size"].exact_pixels is False
    assert calls[0]["kwargs"].get("preview", False) is False


def test_export_runs_on_the_non_droppable_queue(posters_dir, monkeypatch):
    """A preview arriving mid-export must never cancel the file the user asked for."""
    submissions = []
    app = create_app()
    session = get_session(app)
    original = session.renders.submit

    # No default: what the endpoint itself passes is what this pins, rather
    # than the spy quietly supplying the answer the assertion is looking for.
    def spy(fn, *, droppable):
        submissions.append(droppable)
        return original(fn, droppable=droppable)

    monkeypatch.setattr(session.renders, "submit", spy)
    with TestClient(app, base_url=BASE_URL) as client:
        _export(client)
    assert submissions == [False]


def test_the_queue_itself_keeps_jobs_by_default():
    """The other half of the test above: droppable is opt-in, for previews only."""
    assert inspect.signature(RenderQueue.submit).parameters["droppable"].default is False


def test_a_second_export_while_one_is_running_is_refused(posters_dir, monkeypatch):
    """§4.5: 409 is a state, not an error -- one export at a time, like /api/load."""
    app = create_app()
    session = get_session(app)
    gate = threading.Event()
    session.renders.submit(lambda: gate.wait(10))

    submitted = threading.Semaphore(0)
    original = session.renders.submit

    def spy(fn, *, droppable):
        job = original(fn, droppable=droppable)
        submitted.release()
        return job

    monkeypatch.setattr(session.renders, "submit", spy)
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json=VENICE)
        first: list = []
        thread = threading.Thread(target=lambda: first.append(client.post("/api/export")))
        thread.start()
        assert submitted.acquire(timeout=10)        # the slot is claimed
        second = client.post("/api/export")
        gate.set()
        thread.join(10)
    assert second.status_code == 409
    assert second.json() == {"kind": "busy"}
    assert first[0].status_code == 200
    assert len(list(posters_dir.iterdir())) == 1


def test_the_export_slot_is_released_after_a_failure(posters_dir, monkeypatch):
    """A 500 that left the slot claimed would need a server restart to export again."""
    real = export_module.save_figure
    failing = {"now": True}

    def maybe_boom(*args, **kwargs):
        if failing["now"]:
            raise OSError("read-only file system")
        return real(*args, **kwargs)

    monkeypatch.setattr(export_module, "save_figure", maybe_boom)
    app = create_app()
    with TestClient(app, base_url=BASE_URL) as client:
        assert _export(client).status_code == 500
        assert get_session(app).is_exporting() is False
        failing["now"] = False
        assert _export(client).status_code == 200


def test_two_exports_in_the_same_second_are_two_files(posters_dir, monkeypatch):
    """
    The CLI's timestamp has one-second resolution.

    Frozen here rather than raced, because the bug is invisible when the clock
    happens to tick between two clicks -- and silent when it does not: the
    second export replaces the first and reports a filename that now holds
    somebody else's poster.
    """
    def frozen_clock(city, theme, fmt, preview=False):
        slug = city.lower().replace(" ", "_")
        return os.path.join(str(export_module.POSTERS_DIR),
                            f"{slug}_{theme}_20260101_000000.{fmt.lower()}")

    monkeypatch.setattr(export_module.create_map_poster, "generate_output_filename",
                        frozen_clock)
    with TestClient(create_app(), base_url=BASE_URL) as client:
        first = _export(client).json()
        second = _export(client).json()
    assert first["filename"] == "venice_terracotta_20260101_000000.png"
    assert second["filename"] == "venice_terracotta_20260101_000000_2.png"
    assert first["filename"] != second["filename"]
    assert sorted(p.name for p in posters_dir.iterdir()) == [first["filename"],
                                                             second["filename"]]
    # And the collision-suffixed name is still one the download route serves.
    with TestClient(create_app(), base_url=BASE_URL) as client:
        assert client.get(f"/api/download/{second['filename']}").status_code == 200


def test_the_cli_keeps_its_own_output_folder(posters_dir, monkeypatch):
    """
    The CLI's constant is borrowed for the length of one call, and put back.

    Leaving it swapped would mean importing the UI silently redirects
    create_map_poster.py's own output -- and the test suite runs both.
    """
    def boom(*args, **kwargs):
        raise OSError("read-only file system")

    before = create_map_poster.POSTERS_DIR
    with TestClient(create_app(), base_url=BASE_URL) as client:
        assert _export(client).status_code == 200
        assert create_map_poster.POSTERS_DIR == before
        monkeypatch.setattr(export_module, "save_figure", boom)
        assert _export(client).status_code == 500
    assert create_map_poster.POSTERS_DIR == before


def test_a_city_with_separators_in_it_cannot_pick_the_folder(posters_dir):
    """generate_output_filename slugs free text straight into a path (§3.7)."""
    with TestClient(create_app(), base_url=BASE_URL) as client:
        payload = _export(client, {**VENICE, "city": "../../etc/passwd"}).json()
    assert "/" not in payload["filename"] and "\\" not in payload["filename"]
    assert Path(payload["path"]).parent == posters_dir.resolve()


# -- writing it atomically ------------------------------------------------


def test_the_final_name_only_ever_holds_a_complete_poster(posters_dir, monkeypatch):
    """
    Ctrl-C bounds the shutdown at three seconds and the render worker is a
    daemon thread, so a half-written poster at the real name is a file the user
    would double-click and find broken. The bytes go to a temp file first.
    """
    calls = []
    _spy_save(monkeypatch, calls)
    with TestClient(create_app(), base_url=BASE_URL) as client:
        payload = _export(client).json()
    assert calls[0]["target"].name != payload["filename"]
    assert payload["filename"] not in calls[0]["during"]
    assert sorted(p.name for p in posters_dir.iterdir()) == [payload["filename"]]


def test_a_failed_write_leaves_nothing_behind(posters_dir, monkeypatch):
    def half_a_poster(fig, target, size, fmt, **kwargs):
        Path(target).write_bytes(b"\x89PNG half")
        raise OSError("no space left on device")

    monkeypatch.setattr(export_module, "save_figure", half_a_poster)
    with TestClient(create_app(), base_url=BASE_URL) as client:
        assert _export(client).status_code == 500
    assert list(posters_dir.iterdir()) == []


# -- what it says when it fails -------------------------------------------


def test_export_write_failure_uses_the_spec_message(posters_dir, monkeypatch):
    def boom(*args, **kwargs):
        raise OSError("read-only file system")

    monkeypatch.setattr(export_module, "save_figure", boom)
    with TestClient(create_app(), base_url=BASE_URL) as client:
        response = _export(client)
    assert response.status_code == 500
    body = response.json()
    assert body["kind"] == "write"
    assert body["title"] == "Couldn't save the file."
    assert body["body"] == copy.EXPORT_WRITE_FAIL["body"]


def test_the_write_failure_never_names_the_temp_file(posters_dir, monkeypatch):
    """The temp name is plumbing; the file the user asked for is the news."""
    seen = {}

    def boom(fig, target, size, fmt, **kwargs):
        seen["target"] = Path(target)
        raise OSError(f"[Errno 30] Read-only file system: '{target}'")

    monkeypatch.setattr(export_module, "save_figure", boom)
    with TestClient(create_app(), base_url=BASE_URL) as client:
        body = _export(client).json()
    assert str(seen["target"]) not in body["detail"]
    assert seen["target"].name not in body["detail"]
    assert CLI_SHAPE.search(body["detail"])


def test_a_failure_before_the_temp_file_exists_says_nothing_about_it(posters_dir,
                                                                     monkeypatch):
    """mkstemp reports the prefix it tried, which is the temp name half-built."""
    def no_temp_file(*args, **kwargs):
        prefix = kwargs.get("prefix", "")
        raise OSError(f"[Errno 13] Permission denied: "
                      f"'{kwargs.get('dir')}{os.sep}{prefix}a1b2.part'")

    monkeypatch.setattr(export_module.tempfile, "mkstemp", no_temp_file)
    with TestClient(create_app(), base_url=BASE_URL) as client:
        body = _export(client).json()
    assert body["title"] == copy.EXPORT_WRITE_FAIL["title"]
    assert body["body"] == copy.EXPORT_WRITE_FAIL["body"]
    assert ".part" not in body["detail"]
    assert f"{os.sep}.venice" not in body["detail"]
    assert CLI_SHAPE.search(body["detail"])


def test_a_render_failure_is_reported_without_the_temp_path(posters_dir, monkeypatch):
    """A failed export is not superseded by anything -- it must not vanish (§4.5)."""
    logo_temp = os.path.join(tempfile.gettempdir(), "maptoposter-logo-9f2a.png")

    def boom(*args, **kwargs):
        raise RuntimeError(f"cannot identify image file {logo_temp}")

    monkeypatch.setattr(session_module, "render_poster_figure", boom)
    with TestClient(create_app(), base_url=BASE_URL) as client:
        response = _export(client)
    assert response.status_code == 500
    body = response.json()
    assert body["kind"] == "render"
    assert body["title"] == copy.RENDER_FAIL["title"]
    assert logo_temp not in body["body"]
    assert "maptoposter-logo-9f2a.png" in body["body"]
    assert list(posters_dir.iterdir()) == []


def test_an_export_that_never_ran_is_not_answered_as_a_success(posters_dir):
    """Shutdown settles pending jobs by dropping them; job.result is then None."""
    app = create_app()
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json=VENICE)
        get_session(app).renders.close()
        response = client.post("/api/export")
    assert response.status_code == 503
    assert response.json()["title"] == copy.EXPORT_CANCELLED["title"]


# -- what it tells the page -----------------------------------------------


def test_export_publishes_a_done_event_the_client_can_deduplicate(posters_dir):
    """
    The SSE bus replays its last 64 events to every reconnecting client, so a
    done event has to be recognisable as one already handled (Task 9 carry).
    """
    app = create_app()
    with TestClient(app, base_url=BASE_URL) as client:
        first = _export(client).json()
        second = _export(client).json()
    done = [payload for event, payload in get_session(app).events.history()
            if event == "done" and payload.get("kind") == "export"]
    assert [payload["export_id"] for payload in done] == [1, 2]
    assert [payload["filename"] for payload in done] == [first["filename"],
                                                         second["filename"]]
    # Distinct even when two exports inside one second share a filename.
    assert first["export_id"] != second["export_id"]


def test_the_session_remembers_the_last_export(posters_dir):
    app = create_app()
    assert get_session(app).last_export is None
    with TestClient(app, base_url=BASE_URL) as client:
        payload = _export(client).json()
    assert get_session(app).last_export == payload


# -- download (§3.7) ------------------------------------------------------


def test_download_serves_an_exported_file(posters_dir):
    with TestClient(create_app(), base_url=BASE_URL) as client:
        payload = _export(client).json()
        response = client.get(f"/api/download/{payload['filename']}")
    assert response.status_code == 200
    assert response.headers["content-disposition"].startswith("attachment")
    assert payload["filename"] in response.headers["content-disposition"]
    assert response.content == (posters_dir / payload["filename"]).read_bytes()


@pytest.mark.parametrize("name", [
    "../render.py", "..%2Frender.py", "/etc/passwd", "nested/../../render.py",
])
def test_download_refuses_to_escape_the_posters_directory(posters_dir, name):
    with TestClient(create_app(), base_url=BASE_URL) as client:
        assert client.get(f"/api/download/{name}").status_code == 404


def test_download_of_a_missing_file_is_404(posters_dir):
    with TestClient(create_app(), base_url=BASE_URL) as client:
        assert client.get("/api/download/nope.png").status_code == 404


def test_download_only_serves_names_this_server_generates(posters_dir):
    """
    Confinement is the floor, not the whole rule.

    posters/ is a folder the user also drops things in, and the browser asks
    for whatever the page tells it to -- so the name has to look like something
    an export produced before any of it is read off disk.
    """
    (posters_dir / "tax-return.pdf").write_bytes(b"%PDF-1.4 private")
    (posters_dir / "venice_terracotta_20260101_000000.png").write_bytes(b"\x89PNG ok")
    with TestClient(create_app(), base_url=BASE_URL) as client:
        assert client.get("/api/download/tax-return.pdf").status_code == 404
        assert client.get(
            "/api/download/venice_terracotta_20260101_000000.png").status_code == 200


def test_download_refuses_a_link_that_points_out_of_the_folder(posters_dir, tmp_path):
    secret = tmp_path / "secret.png"
    secret.write_bytes(b"\x89PNG secret")
    link = posters_dir / "venice_terracotta_20260101_000001.png"
    try:
        link.symlink_to(secret)
    except (OSError, NotImplementedError):          # unprivileged Windows
        pytest.skip("symlinks unavailable")
    with TestClient(create_app(), base_url=BASE_URL) as client:
        assert client.get(f"/api/download/{link.name}").status_code == 404


# -- reveal (§3.7) --------------------------------------------------------


def test_reveal_is_path_confined(posters_dir, monkeypatch):
    calls = []
    monkeypatch.setattr(export_module.subprocess, "run",
                        lambda *a, **kw: calls.append(a[0]))
    with TestClient(create_app(), base_url=BASE_URL) as client:
        name = _export(client).json()["filename"]
        assert client.post("/api/reveal", json={"name": name}).status_code == 200
        assert client.post("/api/reveal",
                           json={"name": "../render.py"}).status_code == 404
    assert len(calls) == 1
    # A list, never a string: the name is free text the user typed into a city
    # field, and a shell would read anything in it.
    assert isinstance(calls[0], list)
    # Finder and Explorer select the file itself; xdg-open has no equivalent
    # and is handed the folder, so the CI matrix accepts either.
    assert any(part.endswith(name) or part == str(posters_dir.resolve())
               for part in calls[0])


def test_reveal_without_a_name_opens_the_output_folder(posters_dir, monkeypatch):
    """
    §2.7: Open always works, so before the first export it opens posters/ itself.

    Not reveal_in_file_manager's job: every one of its branches takes a sibling
    view of what it is handed, so pointing it at the folder would open whatever
    contains it.
    """
    calls = []
    monkeypatch.setattr(export_module.subprocess, "run",
                        lambda *a, **kw: calls.append(a[0]))
    with TestClient(create_app(), base_url=BASE_URL) as client:
        assert client.post("/api/reveal", json={}).status_code == 200
    tool = "open" if sys.platform == "darwin" else (
        "explorer" if os.name == "nt" else "xdg-open")
    assert calls == [[tool, str(posters_dir)]]
    # The select flags are what would open the parent instead of this folder.
    assert not any(part.startswith("-R") or part.startswith("/select")
                   for part in calls[0])


def test_reveal_makes_the_output_folder_it_opens(tmp_path, monkeypatch):
    """A fresh install has never exported, so the folder is not there yet -- and
    a button that opens nothing is exactly what §2.7's "always works" rules out."""
    directory = tmp_path / "posters"
    monkeypatch.setattr(export_module, "POSTERS_DIR", directory)
    calls = []
    monkeypatch.setattr(export_module.subprocess, "run",
                        lambda *a, **kw: calls.append(a[0]))
    with TestClient(create_app(), base_url=BASE_URL) as client:
        assert client.post("/api/reveal", json={}).status_code == 200
    assert directory.is_dir()
    assert calls[0][-1] == str(directory)


def test_reveal_with_a_name_it_cannot_confine_is_still_404(posters_dir, monkeypatch):
    """Absent means the folder; present means a file, confined. Nothing between."""
    monkeypatch.setattr(export_module.subprocess, "run",
                        lambda *a, **kw: pytest.fail("nothing to reveal"))
    with TestClient(create_app(), base_url=BASE_URL) as client:
        assert client.post("/api/reveal", json={"name": 7}).status_code == 404
        assert client.post("/api/reveal", json={"name": ""}).status_code == 404
        assert client.post("/api/reveal", json={"name": None}).status_code == 404


# -- cache (§2.7) ---------------------------------------------------------


def test_clear_cache_removes_pickles_and_reports_bytes(cache_dirs):
    (cache_dirs / "graph_1_2_667_all.pkl").write_bytes(b"0" * 100)
    (cache_dirs / "osmnx").mkdir()
    (cache_dirs / "osmnx" / "resp.json").write_bytes(b"0" * 20)
    with TestClient(create_app(), base_url=BASE_URL) as client:
        payload = client.post("/api/cache/clear").json()
    assert payload["removed"] == 2
    assert payload["freed_bytes"] == 120
    assert payload["cache_bytes"] == 0
    assert list(cache_dirs.rglob("*.pkl")) == []


def test_clear_cache_leaves_everything_it_did_not_write(cache_dirs):
    """
    CACHE_DIR is a path the user can point anywhere, and the default sits in a
    checkout. Clearing it is "delete what this app wrote", not "empty the
    folder" -- a button that eats a neighbouring build cache is unforgivable.
    """
    (cache_dirs / "graph_1_2_667_all.pkl").write_bytes(b"0" * 100)
    (cache_dirs / "webpack-cache").mkdir()
    (cache_dirs / "webpack-cache" / "0.pack").write_bytes(b"0" * 4000)
    (cache_dirs / "notes.txt").write_bytes(b"mine")
    with TestClient(create_app(), base_url=BASE_URL) as client:
        payload = client.post("/api/cache/clear").json()
    assert {key: payload[key] for key in ("removed", "freed_bytes", "cache_bytes")} \
        == {"removed": 1, "freed_bytes": 100, "cache_bytes": 0}
    assert (cache_dirs / "webpack-cache" / "0.pack").read_bytes() == b"0" * 4000
    assert (cache_dirs / "notes.txt").read_bytes() == b"mine"


def test_clearing_an_empty_cache_reports_nothing(cache_dirs, monkeypatch):
    monkeypatch.setattr(catalog_module, "CACHE_DIR", cache_dirs / "gone")
    with TestClient(create_app(), base_url=BASE_URL) as client:
        payload = client.post("/api/cache/clear").json()
    assert {key: payload[key] for key in ("removed", "freed_bytes", "cache_bytes")} \
        == {"removed": 0, "freed_bytes": 0, "cache_bytes": 0}


def test_the_cache_directory_is_anchored_not_relative_to_the_cwd(tmp_path,
                                                                 monkeypatch):
    """The same city must not be re-downloaded per directory (and Clear cache
    must not empty a folder that is not the one being filled)."""
    if "CACHE_DIR" in os.environ:
        pytest.skip("$CACHE_DIR overrides the anchor by design")
    monkeypatch.chdir(tmp_path)
    assert Path(osm_fetch.CACHE_DIR).is_absolute()
    assert Path(osm_fetch.CACHE_DIR).parent == Path(osm_fetch.__file__).resolve().parent


def test_clear_cache_is_refused_while_an_export_is_running(posters_dir, cache_dirs,
                                                           monkeypatch):
    """
    §2.7 against §3.7: forget_loaded blanks session.data, and export_poster
    reads that data lazily on the render worker.

    So a clear landing while an export waits its turn in the queue -- or while
    render_options is downloading a font -- hands the user a real filename
    holding a poster with no map on it, and answers 200 while it does. 409 is a
    state, not an error: the same answer /api/export gives a second click.
    """
    app = create_app()
    session = get_session(app)
    pickle = cache_dirs / "graph_1_2_667_all.pkl"
    pickle.write_bytes(b"0" * 100)

    # The queue is blocked, so the export owns the slot without having started:
    # exactly the window the clear used to walk into.
    gate = threading.Event()
    session.renders.submit(lambda: gate.wait(10))
    submitted = threading.Semaphore(0)
    original = session.renders.submit

    def spy(fn, *, droppable):
        job = original(fn, droppable=droppable)
        submitted.release()
        return job

    monkeypatch.setattr(session.renders, "submit", spy)
    data = FetchedData(graph=None, water=None, parks=None, point=(0.0, 0.0))
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json=VENICE)
        session.data = data
        session.mark_loaded("Venice, Italy", edge_count=84213)
        exported: list = []
        thread = threading.Thread(
            target=lambda: exported.append(client.post("/api/export")))
        thread.start()
        assert submitted.acquire(timeout=10)         # the export slot is claimed
        refused = client.post("/api/cache/clear")
        assert refused.status_code == 409
        assert refused.json() == {"kind": "busy", **copy.formatted(copy.CACHE_BUSY)}
        # Neither half of what the export is about to read was touched.
        assert session.data is data
        assert session.loaded is not None
        assert pickle.read_bytes() == b"0" * 100
        gate.set()
        thread.join(10)
        assert exported[0].status_code == 200
        # And the same click goes through the moment the export is finished.
        cleared = client.post("/api/cache/clear")
    assert cleared.status_code == 200
    assert cleared.json()["removed"] == 1
    assert not pickle.exists()


def test_clear_cache_leaves_the_ui_able_to_load_again(cache_dirs):
    """
    §2.7 with the Task 14 carry: the files this map was downloaded from are
    exactly what the button deletes, so a session that goes on claiming the city
    is loaded leaves Load disabled on "This map is already loaded" -- with no way
    left to fetch the city whose download was just deleted.
    """
    app = create_app()
    session = get_session(app)
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json=VENICE)
        session.mark_loaded("Venice, Italy", edge_count=84213)
        assert session.needs_fetch() is False
        payload = client.post("/api/cache/clear").json()
        # And the same verdict on the next question anyone asks.
        echo = client.post("/api/settings", json=VENICE).json()
    assert payload["server"]["needs_fetch"] is True
    assert payload["server"]["loaded"] is None
    # §3.6's banner is about settings the user changed, and nobody changed any.
    assert payload["server"]["stale"] is None
    assert (echo["needs_fetch"], echo["loaded"], echo["stale"]) == (True, None, None)


def test_clear_cache_drops_the_data_the_forgotten_map_was_drawn_from(cache_dirs):
    """The record and the graph go together: a session claiming no map while
    still rendering one would export a poster of a city it says it hasn't got."""
    app = create_app()
    session = get_session(app)
    session.data = object()
    session.mark_loaded("Venice, Italy")
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/cache/clear")
    assert session.data is None and session.loaded is None


def test_clear_cache_survives_a_file_it_cannot_delete(cache_dirs, monkeypatch):
    (cache_dirs / "keep.pkl").write_bytes(b"0" * 10)
    (cache_dirs / "go.pkl").write_bytes(b"0" * 5)

    real_unlink = Path.unlink

    def stubborn(self, *args, **kwargs):
        if self.name == "keep.pkl":
            raise PermissionError("in use")
        return real_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", stubborn)
    with TestClient(create_app(), base_url=BASE_URL) as client:
        payload = client.post("/api/cache/clear").json()
    assert payload["removed"] == 1
    assert payload["freed_bytes"] == 5
