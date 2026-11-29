"""Offline tests for scripts/fetch.py (urllib.request.urlopen is monkeypatched)."""

import importlib.util
import io
import json
import urllib.error
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
FETCH = REPO / "scripts" / "fetch.py"

VERTICALS = [
    {"slug": "finance", "label": "personal finance", "env": "TASK_ID_FINANCE"},
    {"slug": "saas", "label": "B2B SaaS", "env": "TASK_ID_SAAS"},
]


def load_fetch(tmp_path, monkeypatch, verticals=None):
    spec = importlib.util.spec_from_file_location("fetch_mod", FETCH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    root = tmp_path / "repo"
    (root / "data").mkdir(parents=True)
    (root / "data" / "verticals.json").write_text(
        json.dumps(VERTICALS if verticals is None else verticals),
        encoding="utf-8",
    )
    monkeypatch.setattr(mod, "ROOT", root)
    monkeypatch.setattr(mod, "DATA_DIR", root / "data")
    monkeypatch.setattr(mod, "VERTICALS_FILE", root / "data" / "verticals.json")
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
    monkeypatch.setenv("TASK_ID_FINANCE", "task-finance")
    monkeypatch.setenv("TASK_ID_SAAS", "task-saas")


def routing(seen, fail_slug=None, error=None):
    """Build a fake urlopen that answers per task id."""

    def fake_urlopen(req, timeout=None):
        seen.append(req)
        if "actor-tasks" in req.full_url:
            if fail_slug and fail_slug in req.full_url:
                raise error
            return FakeResp(json.dumps(make_payload()).encode())
        return FakeResp(json.dumps([{"query": "q", "sources": []}]).encode())

    return fake_urlopen


def test_success_writes_file(env, tmp_path, monkeypatch, capsys):
    mod = load_fetch(tmp_path, monkeypatch)
    seen = []
    monkeypatch.setattr(mod.urllib.request, "urlopen", routing(seen))
    assert mod.main() == 0
    root = mod.ROOT
    out = root / "data" / "finance" / "raw" / "2026-11-29.json"
    assert out.exists()
    assert json.loads(out.read_text()) == [{"query": "q", "sources": []}]
    assert (root / "data" / "saas" / "raw" / "2026-11-29.json").exists()
    assert len(seen) == 4
    assert seen[0].get_header("Authorization") == "Bearer secret-token-xyz"
    assert "secret-token-xyz" not in out.read_text()


def test_existing_file_not_overwritten(env, tmp_path, monkeypatch, capsys):
    mod = load_fetch(tmp_path, monkeypatch)
    dest = mod.ROOT / "data" / "finance" / "raw" / "2026-11-29.json"
    dest.parent.mkdir(parents=True)
    dest.write_text("ORIGINAL")
    seen = []
    monkeypatch.setattr(mod.urllib.request, "urlopen", routing(seen))
    assert mod.main() == 0
    assert dest.read_text() == "ORIGINAL"
    out = capsys.readouterr().out
    assert "finance: exists" in out
    # one exists-check request for finance, two requests for saas
    assert len(seen) == 3


def test_http_401_exit_1(env, tmp_path, monkeypatch, capsys):
    mod = load_fetch(tmp_path, monkeypatch)

    def fake_urlopen(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)

    monkeypatch.setattr(mod.urllib.request, "urlopen", fake_urlopen)
    assert mod.main() == 1
    captured = capsys.readouterr()
    assert "401" in captured.out
    assert "::warning::finance: HTTP 401" in captured.out
    assert "::warning::saas: HTTP 401" in captured.out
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
    for p in (mod.ROOT / "data").rglob("*.json"):
        assert "secret-token-xyz" not in p.read_text()


def test_missing_env_exit_1(tmp_path, monkeypatch, capsys):
    mod = load_fetch(tmp_path, monkeypatch)
    monkeypatch.setenv("APIFY_TOKEN", "secret-token-xyz")
    monkeypatch.delenv("TASK_ID_FINANCE", raising=False)
    monkeypatch.delenv("TASK_ID_SAAS", raising=False)
    assert mod.main() == 1
    captured = capsys.readouterr()
    assert "::warning::finance: missing env TASK_ID_FINANCE" in captured.out
    assert "::warning::saas: missing env TASK_ID_SAAS" in captured.out


def test_missing_token_exit_1_no_warnings(tmp_path, monkeypatch, capsys):
    mod = load_fetch(tmp_path, monkeypatch)
    monkeypatch.delenv("APIFY_TOKEN", raising=False)
    monkeypatch.setenv("TASK_ID_FINANCE", "task-finance")
    monkeypatch.setenv("TASK_ID_SAAS", "task-saas")
    seen = []
    monkeypatch.setattr(mod.urllib.request, "urlopen", routing(seen))
    assert mod.main() == 1
    captured = capsys.readouterr()
    assert "APIFY_TOKEN must be set" in captured.err
    assert "::warning::" not in captured.out
    assert seen == []


def test_one_ok_one_fail(env, tmp_path, monkeypatch, capsys):
    mod = load_fetch(tmp_path, monkeypatch)
    seen = []
    error = urllib.error.HTTPError("u", 500, "Server Error", {}, None)
    monkeypatch.setattr(
        mod.urllib.request, "urlopen", routing(seen, fail_slug="task-saas",
                                               error=error)
    )
    assert mod.main() == 1
    captured = capsys.readouterr()
    assert (mod.ROOT / "data" / "finance" / "raw" / "2026-11-29.json").exists()
    assert not (mod.ROOT / "data" / "saas").exists()
    assert "::warning::saas: HTTP 500" in captured.out
    assert "::warning::finance:" not in captured.out


def test_warning_goes_to_stdout(env, tmp_path, monkeypatch, capsys):
    mod = load_fetch(tmp_path, monkeypatch)
    seen = []
    error = urllib.error.HTTPError("u", 401, "Unauthorized", {}, None)
    monkeypatch.setattr(
        mod.urllib.request, "urlopen", routing(seen, fail_slug="task-saas",
                                               error=error)
    )
    mod.main()
    captured = capsys.readouterr()
    assert "::warning::saas: HTTP 401" in captured.out
    assert "::warning::saas: HTTP 401" not in captured.err


def test_both_ok_exit_0(env, tmp_path, monkeypatch, capsys):
    mod = load_fetch(tmp_path, monkeypatch)
    seen = []
    monkeypatch.setattr(mod.urllib.request, "urlopen", routing(seen))
    assert mod.main() == 0
    assert (mod.ROOT / "data" / "finance" / "raw" / "2026-11-29.json").exists()
    assert (mod.ROOT / "data" / "saas" / "raw" / "2026-11-29.json").exists()
    assert "::warning::" not in capsys.readouterr().out


def test_existing_counts_as_success(env, tmp_path, monkeypatch, capsys):
    mod = load_fetch(tmp_path, monkeypatch)
    dest = mod.ROOT / "data" / "finance" / "raw" / "2026-11-29.json"
    dest.parent.mkdir(parents=True)
    dest.write_text("ORIGINAL")
    seen = []
    monkeypatch.setattr(mod.urllib.request, "urlopen", routing(seen))
    assert mod.main() == 0
    out = capsys.readouterr().out
    assert "finance: exists" in out
    assert (mod.ROOT / "data" / "saas" / "raw" / "2026-11-29.json").exists()
    assert "::warning::" not in out


def test_bad_response_is_failure(env, tmp_path, monkeypatch, capsys):
    mod = load_fetch(tmp_path, monkeypatch)
    seen = []

    def fake_urlopen(req, timeout=None):
        seen.append(req)
        if "actor-tasks" in req.full_url:
            return FakeResp(json.dumps(make_payload()).encode())
        return FakeResp(b"not json")

    monkeypatch.setattr(mod.urllib.request, "urlopen", fake_urlopen)
    assert mod.main() == 1
    captured = capsys.readouterr()
    assert "::warning::finance: bad response" in captured.out
    assert "::warning::saas: bad response" in captured.out
    assert not (mod.ROOT / "data" / "finance" / "raw").exists()


def test_missing_verticals_file_exit_1(tmp_path, monkeypatch, capsys):
    mod = load_fetch(tmp_path, monkeypatch)
    monkeypatch.setenv("APIFY_TOKEN", "secret-token-xyz")
    mod.VERTICALS_FILE.unlink()
    assert mod.main() == 1
    assert "bad verticals.json" in capsys.readouterr().err
