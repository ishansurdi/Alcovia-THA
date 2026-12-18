import pytest
from fastapi.testclient import TestClient

from app.data_cleaner import DataCleaner
from app.main import create_app
from app.store import DataStore


@pytest.fixture
def paths(tmp_path):
    """A private cleaned copy of the data and action log per test, so tests never touch the repo's files."""
    DataCleaner(out_dir=tmp_path / "data").run()
    return tmp_path / "data", tmp_path / "actions_log.jsonl"


@pytest.fixture
def client(paths):
    return TestClient(create_app(DataStore(*paths)))


@pytest.fixture
def call(client):
    def _call(tool: str, caller_id: str, role: str, args: dict | None = None) -> dict:
        body = {"caller_id": caller_id, "role": role, "args": args or {}}
        return client.post(f"/tools/{tool}", json=body).json()
    return _call


def error_code(response: dict) -> str | None:
    return None if response["ok"] else response["error"]["code"]
