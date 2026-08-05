"""API wiring tests. /health needs no network. Run: pip install -e ".[test]" && python tests/test_api.py"""

from types import SimpleNamespace

from fastapi.testclient import TestClient

from voiceagent.api import app
from voiceagent.moss_store import _shape_sources

client = TestClient(app)


def test_health():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"ok": True}


def test_routes_registered():
    paths = {route.path for route in app.routes}
    assert {"/", "/health", "/ask", "/describe", "/ingest"} <= paths


def test_ui_served():
    r = client.get("/")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    assert "Support Assistant" in r.text  # the reskinned support-deflection UI rendered


def test_shape_sources():
    docs = [
        SimpleNamespace(text="refund window is 30 days", metadata={"page": 3, "source": "handbook"}),
        SimpleNamespace(text="   ", metadata={"page": 9, "source": "handbook"}),  # empty -> skipped
        SimpleNamespace(text="no metadata here", metadata=None),  # missing metadata -> None fields
    ]
    shaped = _shape_sources(docs)
    assert shaped == [
        {"text": "refund window is 30 days", "page": 3, "source": "handbook"},
        {"text": "no metadata here", "page": None, "source": None},
    ]
    assert _shape_sources([]) == []  # no network, no secrets


if __name__ == "__main__":
    test_health()
    test_routes_registered()
    test_ui_served()
    test_shape_sources()
    print("✓ api + ui wiring tests passed")
