"""Offline tests for scripts/fetch.py (urllib.request.urlopen is monkeypatched)."""

import importlib.util
import io
import json
import urllib.error
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
FETCH = REPO / "scripts" / "fetch.py"


def load_fetch(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("fetch_mod", FETCH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "ROOT", tmp_path)
    monkeypatch.setattr(mod, "RAW_DIR", tmp_path / "data" / "raw")
    return mod


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()
        return False


def make_payload(started="2026-11-29T14:00:05.123Z", dataset="DS1"):
    return {"data": {"startedAt": started, "defaultDatasetId": dataset}}


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("APIFY_TOKEN", "secret-token-xyz")
    monkeypatch.setenv("TASK_ID", "task123")


def test_success_writes_file(env, tmp_path, monkeypatch, capsys):
    mod = load_fetch(tmp_path, monkeypatch)
    seen = []

    def fake_urlopen(req, timeout=None):
        seen.append(req)
        if "actor-tasks" in req.full_url:
            return FakeResp(json.dumps(make_payload()).encode())
        return FakeResp(json.dumps([{"query": "q", "sources": []}]).encode())

    monkeypatch.setattr(mod.urllib.request, "urlopen", fake_urlopen)
    assert mod.main() == 0
    out = tmp_path / "data" / "raw" / "2026-11-29.json"
    assert out.exists()
    assert json.loads(out.read_text()) == [{"query": "q", "sources": []}]
    assert len(seen) == 2
    assert seen[0].get_header("Authorization") == "Bearer secret-token-xyz"
    assert "secret-token-xyz" not in out.read_text()


def test_existing_file_not_overwritten(env, tmp_path, monkeypatch, capsys):
    mod = load_fetch(tmp_path, monkeypatch)
    dest = tmp_path / "data" / "raw" / "2026-11-29.json"
    dest.parent.mkdir(parents=True)
    dest.write_text("ORIGINAL")

    def fake_urlopen(req, timeout=None):
        return FakeResp(json.dumps(make_payload()).encode())

    monkeypatch.setattr(mod.urllib.request, "urlopen", fake_urlopen)
    assert mod.main() == 0
    assert dest.read_text() == "ORIGINAL"
    assert "exists" in capsys.readouterr().out


def test_http_401_exit_1(env, tmp_path, monkeypatch, capsys):
    mod = load_fetch(tmp_path, monkeypatch)

    def fake_urlopen(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)

    monkeypatch.setattr(mod.urllib.request, "urlopen", fake_urlopen)
    assert mod.main() == 1
    captured = capsys.readouterr()
    assert "401" in captured.err
    assert "secret-token-xyz" not in captured.out + captured.err


def test_token_not_printed(env, tmp_path, monkeypatch, capsys):
    mod = load_fetch(tmp_path, monkeypatch)

    def fake_urlopen(req, timeout=None):
        if "actor-tasks" in req.full_url:
            return FakeResp(json.dumps(make_payload()).encode())
        return FakeResp(b"[]")

    monkeypatch.setattr(mod.urllib.request, "urlopen", fake_urlopen)
    mod.main()
    captured = capsys.readouterr()
    assert "secret-token-xyz" not in captured.out + captured.err


def test_missing_env_exit_1(tmp_path, monkeypatch, capsys):
    mod = load_fetch(tmp_path, monkeypatch)
    monkeypatch.delenv("APIFY_TOKEN", raising=False)
    monkeypatch.delenv("TASK_ID", raising=False)
    assert mod.main() == 1
