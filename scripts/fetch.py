#!/usr/bin/env python3
"""Download the last successful weekly dataset for every vertical.

Reads data/verticals.json, then for each vertical reads its own task-id
environment variable (for example TASK_ID_FINANCE) and writes the dataset
items to data/<slug>/raw/<YYYY-MM-DD>.json, where the date is the run's
startedAt date in UTC. Standard library only.

A failure in one vertical prints a GitHub Actions warning to stdout and does
not stop the other verticals. The exit code is 1 if any vertical failed.
"""

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API = "https://api.apify.com/v2"
ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
VERTICALS_FILE = DATA_DIR / "verticals.json"


def load_verticals():
    """Read data/verticals.json. Raise ValueError on a missing or bad file."""
    if not VERTICALS_FILE.exists():
        raise ValueError(f"missing {VERTICALS_FILE}")
    raw = json.loads(VERTICALS_FILE.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError("verticals.json must be a JSON array")
    if not raw:
        raise ValueError("no verticals")
    out = []
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("each vertical must be an object")
        for key in ("slug", "label", "env"):
            value = item.get(key)
            if not isinstance(value, str) or not value:
                raise ValueError(f"vertical missing {key}: {item!r}")
        out.append({"slug": item["slug"], "label": item["label"],
                    "env": item["env"]})
    return out


def _get_json(url, token):
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + token})
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read().decode("utf-8"))


def run_date(started_at):
    """Turn an Apify ISO timestamp into a YYYY-MM-DD date string (UTC)."""
    text = started_at.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return started_at[:10]
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d")


def fetch_vertical(v, token):
    """Fetch one vertical. Return (ok, reason)."""
    slug = v["slug"]
    task_id = os.environ.get(v["env"], "")
    if not task_id:
        return False, f"missing env {v['env']}"

    task = urllib.parse.quote(task_id, safe="")
    try:
        run = _get_json(
            f"{API}/actor-tasks/{task}/runs/last?status=SUCCEEDED", token
        )
        data = run["data"]
        start = data["startedAt"]
        dataset_id = data["defaultDatasetId"]
        day = run_date(start)
        out = DATA_DIR / slug / "raw" / f"{day}.json"
        if out.exists():
            print(f"{slug}: exists")
            return True, ""
        items = _get_json(
            f"{API}/datasets/{urllib.parse.quote(dataset_id, safe='')}"
            "/items?clean=true&format=json",
            token,
        )
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}"
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", exc)
        return False, f"URLError {reason}"
    except (KeyError, ValueError, TypeError) as exc:
        return False, f"bad response: {type(exc).__name__}: {exc}"

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(items, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    print(f"{slug}: wrote {out.relative_to(ROOT)} ({len(items)} items)")
    return True, ""


def main():
    token = os.environ.get("APIFY_TOKEN", "")
    if not token:
        print("APIFY_TOKEN must be set", file=sys.stderr)
        return 1
    try:
        verticals = load_verticals()
    except (ValueError, OSError) as exc:
        print(f"bad verticals.json: {exc}", file=sys.stderr)
        return 1

    failed = []
    for v in verticals:
        ok, reason = fetch_vertical(v, token)
        if not ok:
            print(f"::warning::{v['slug']}: {reason}")
            failed.append(v["slug"])
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
