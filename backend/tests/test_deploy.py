"""The single-origin deployment (deploy/server.py) must not let the static
mount shadow the API, or serve anything outside frontend/."""

import importlib

import pytest
from fastapi.testclient import TestClient
from tests.test_api import client  # noqa: F401  (fixture: builds a test DB, sets FINGERPRINT_DB)


@pytest.fixture
def deployed(client):  # noqa: F811
    import backend.api.app as api_mod
    importlib.reload(api_mod)
    import deploy.server as server
    importlib.reload(server)
    return TestClient(server.app)


def test_api_routes_win_over_static_mount(deployed):
    assert deployed.get("/health").json()["status"] == "ok"
    assert deployed.get("/tracks").status_code == 200


def test_frontend_is_served_at_root(deployed):
    page = deployed.get("/")
    assert page.status_code == 200
    assert "<html" in page.text.lower()
    assert deployed.get("/app.js").status_code == 200


def test_static_mount_refuses_paths_outside_frontend(deployed):
    for path in ("/../backend/api/app.py", "/%2e%2e/requirements.txt",
                 "/..%2fdata/manifest.json"):
        assert deployed.get(path).status_code == 404, path
