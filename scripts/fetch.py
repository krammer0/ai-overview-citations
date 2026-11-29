#!/usr/bin/env python3
"""Download the last successful weekly dataset from an Apify actor task.

Reads APIFY_TOKEN and TASK_ID from the environment and writes the dataset
items to data/raw/<YYYY-MM-DD>.json, where the date is the run's startedAt
date in UTC. Standard library only.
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
RAW_DIR = ROOT / "data" / "raw"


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


def main():
    token = os.environ.get("APIFY_TOKEN", "")
    task_id = os.environ.get("TASK_ID", "")
    if not token or not task_id:
        print("APIFY_TOKEN and TASK_ID must be set", file=sys.stderr)
        return 1

    task = urllib.parse.quote(task_id, safe="")
    try:
        run = _get_json(
            f"{API}/actor-tasks/{task}/runs/last?status=SUCCEEDED", token
        )
        data = run["data"]
        start = data["startedAt"]
        dataset_id = data["defaultDatasetId"]
        day = run_date(start)
        out = RAW_DIR / f"{day}.json"
        if out.exists():
            print("exists")
            return 0
        items = _get_json(
            f"{API}/datasets/{urllib.parse.quote(dataset_id, safe='')}"
            "/items?clean=true&format=json",
            token,
        )
    except urllib.error.HTTPError as exc:
        print(f"HTTP {exc.code}", file=sys.stderr)
        return 1
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", exc)
        print(f"URLError {reason}", file=sys.stderr)
        return 1
    except (KeyError, ValueError) as exc:
        print(f"bad response: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(items, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    print(f"wrote {out.relative_to(ROOT)} ({len(items)} items)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
