"""Shared offline fixtures. Nothing in this file may touch the network."""

import matplotlib

matplotlib.use("Agg")

import networkx as nx  # noqa: E402
import pytest  # noqa: E402

import render  # noqa: E402

THEME = {
    "bg": "#FFFFFF", "text": "#000000", "gradient_color": "#FFFFFF",
    "water": "#C0C0C0", "parks": "#F0F0F0", "road_motorway": "#0A0A0A",
    "road_primary": "#1A1A1A", "road_secondary": "#2A2A2A",
    "road_tertiary": "#3A3A3A", "road_residential": "#4A4A4A",
    "road_default": "#5A5A5A",
}


@pytest.fixture
def stub_osm(monkeypatch):
    """
    Neutralise the three OSMnx calls render.py makes, so tests stay offline and fast.

    project_graph and project_geometry become the identity, so crop limits come
    back in the graph's own lon/lat numbers and are easy to assert on; plot_graph
    records its kwargs instead of drawing line segments. Returns the recording dict.
    """
    calls = {}

    def fake_plot_graph(g, **kwargs):
        calls["plot_graph"] = kwargs
        return None, kwargs.get("ax")

    monkeypatch.setattr(render.ox, "project_graph", lambda g: g)
    monkeypatch.setattr(render.ox, "plot_graph", fake_plot_graph)
    monkeypatch.setattr(render.ox.projection, "project_geometry",
                        lambda geom, crs=None, to_crs=None: (geom, to_crs))
    return calls


class _Recorder:
    """A ProgressFn that keeps every (event, payload) pair it is handed."""

    def __init__(self):
        self.calls = []

    def __call__(self, event, payload):
        self.calls.append((event, payload))

    @property
    def events(self):
        return [event for event, _ in self.calls]

    def payload(self, event):
        """The payload of the one occurrence of `event`; fails if there isn't exactly one."""
        matches = [payload for name, payload in self.calls if name == event]
        assert len(matches) == 1, f"expected exactly one {event!r}, got {len(matches)}"
        return matches[0]


@pytest.fixture
def progress_recorder():
    """Records the progress stages a pipeline emits, for asserting on the contract."""
    return _Recorder()


@pytest.fixture
def tiny_graph():
    """Two edges near the Venice centre: one residential, one motorway."""
    g = nx.MultiDiGraph()
    g.graph["crs"] = "EPSG:4326"
    g.add_node(1, x=12.3345, y=45.4371)
    g.add_node(2, x=12.3365, y=45.4391)
    g.add_edge(1, 2, highway="residential", length=100.0)
    g.add_edge(2, 1, highway="motorway", length=100.0)
    return g
