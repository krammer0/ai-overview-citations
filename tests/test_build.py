"""Offline tests for scripts/build.py."""

import importlib.util
import json
import shutil
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
FIXTURE = Path("/tmp/ds/freetool/fixture")
BUILD = REPO / "scripts" / "build.py"


def load_build():
    spec = importlib.util.spec_from_file_location("build_mod", BUILD)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


build = load_build()


def item(query, sources, text="Summary text."):
    return {
        "query": query,
        "type": "live",
        "text": text,
        "sources": [
            {"url": s[0], "title": s[1], "description": "d"} for s in sources
        ],
    }


def setup_repo(tmp_path, weeks, tracked=30):
    root = tmp_path / "repo"
    (root / "data" / "raw").mkdir(parents=True)
    (root / "scripts").mkdir()
    shutil.copy(BUILD, root / "scripts" / "build.py")
    (root / "data" / "queries.txt").write_text(
        "\n".join(f"question {i}" for i in range(tracked)) + "\n", encoding="utf-8"
    )
    for name, rows in weeks.items():
        (root / "data" / "raw" / f"{name}.json").write_text(
            json.dumps(rows), encoding="utf-8"
        )
    return root


def run_build(root, monkeypatch, capsys=None):
    monkeypatch.setattr(build, "ROOT", root)
    monkeypatch.setattr(build, "RAW_DIR", root / "data" / "raw")
    monkeypatch.setattr(build, "QUERIES_FILE", root / "data" / "queries.txt")
    monkeypatch.setattr(build, "DOCS", root / "docs")
    assert build.main() == 0
    return json.loads((root / "docs" / "data" / "latest.json").read_text())


# ------------------------------------------------------------ domain parsing


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://www.Fidelity.com/x?y=1", "fidelity.com"),
        ("https://WWW.Example.COM", "example.com"),
        ("http://sub.example.com/a", "sub.example.com"),
        (None, None),
        ("", None),
        ("not a url", None),
        ("mailto:a@example.com", None),
        ("/relative/path", None),
    ],
)
def test_norm_domain(url, expected):
    assert build.norm_domain(url) == expected


def test_same_domain_twice_in_one_question_counts_once():
    rows = [
        item("q1", [("https://a.com/1", "A"), ("https://www.a.com/2", "A2")]),
        item("q2", [("https://a.com/3", "A")]),
    ]
    ranking = build.rank_week(build.load_week(_write(rows)))
    assert len(ranking) == 1
    assert ranking[0]["domain"] == "a.com"
    assert ranking[0]["questions"] == 2
    # best positions are 1 for both questions
    assert ranking[0]["avg_best_position"] == 1


def _write(rows, tmp_path=None):
    import tempfile

    fd = Path(tempfile.mkdtemp()) / "w.json"
    fd.write_text(json.dumps(rows), encoding="utf-8")
    return fd


def test_null_url_and_no_hostname_skipped():
    rows = [item("q1", [(None, "x"), ("not a url", "y"), ("https://b.com/1", "B")])]
    ranking = build.rank_week(build.load_week(_write(rows)))
    assert [r["domain"] for r in ranking] == ["b.com"]


# ---------------------------------------------------------------- ordering


def test_sort_by_count_then_avg_position_then_alpha():
    rows = [
        # a.com: two questions, best positions 2 and 1 -> avg 1.5
        item("q1", [("https://x.com/1", "X"), ("https://a.com/9", "A")]),
        item("q2", [("https://a.com/1", "A")]),
    ]
    ranking = build.rank_week(build.load_week(_write(rows)))
    assert ranking[0]["domain"] == "a.com"
    assert ranking[0]["questions"] == 2
    assert ranking[0]["avg_best_position"] == 1.5
    assert ranking[1]["domain"] == "x.com"


def test_tie_break_alpha_when_count_and_position_equal():
    rows = [
        item("q1", [("https://zeta.com/1", "Z")]),
        item("q2", [("https://alpha.com/1", "A")]),
    ]
    ranking = build.rank_week(build.load_week(_write(rows)))
    assert [r["domain"] for r in ranking] == ["alpha.com", "zeta.com"]


# ---------------------------------------------------------------- changes


def test_single_week_all_new():
    rows = [item("q1", [("https://a.com/1", "A")])]
    ranking = build.rank_week(build.load_week(_write(rows)))
    build.apply_changes(ranking, None)
    assert ranking[0]["change"] == "new"


def test_two_weeks_up_down_new(tmp_path, monkeypatch):
    w1 = [
        item("q1", [("https://a.com/1", "A"), ("https://b.com/2", "B")]),
        item("q2", [("https://a.com/1", "A")]),
    ]
    w2 = [
        # b now leads on both questions; a drops; d is new
        item("q1", [("https://b.com/1", "B"), ("https://a.com/2", "A")]),
        item("q2", [("https://b.com/1", "B"), ("https://a.com/2", "A"),
                    ("https://d.com/3", "D")]),
    ]
    root = setup_repo(tmp_path, {"2026-01-05": w1, "2026-01-12": w2})
    latest = run_build(root, monkeypatch)
    by_dom = {r["domain"]: r for r in latest["ranking"]}
    assert by_dom["b.com"]["change"].startswith("up")
    assert by_dom["b.com"]["rank"] == 1
    assert by_dom["a.com"]["change"].startswith("down")
    assert by_dom["d.com"]["change"] == "new"
    assert by_dom["d.com"]["prev_rank"] is None


# ------------------------------------------------------------------- build


def test_stats_and_outputs(tmp_path, monkeypatch):
    rows = [
        item("q1", [("https://a.com/1", "A"), ("https://b.com/2", "B")],
             text="x" * 500),
        item("q2", [("https://a.com/1", "A")]),
    ]
    root = setup_repo(tmp_path, {"2026-01-12": rows}, tracked=30)
    latest = run_build(root, monkeypatch)
    assert latest["stats"]["covered"] == 2
    assert latest["stats"]["tracked"] == 30
    assert latest["stats"]["domains"] == 2
    assert latest["stats"]["avg_cites"] == 1.5
    docs = root / "docs"
    for name in ("index.html", "questions.html", "domain.html",
                 "sitemap.xml", "robots.txt"):
        assert (docs / name).exists()
    assert (docs / "data" / "2026-01-12.json").exists()
    assert (docs / "data" / "history.json").exists()
    q = (docs / "questions.html").read_text()
    assert "…" in q  # excerpt truncated


def test_deterministic_rerun(tmp_path, monkeypatch):
    rows = [item("q1", [("https://a.com/1", "A")], text="hello world")]
    root = setup_repo(tmp_path, {"2026-01-12": rows})
    run_build(root, monkeypatch)
    first = {p: p.read_bytes() for p in (root / "docs").rglob("*") if p.is_file()}
    run_build(root, monkeypatch)
    second = {p: p.read_bytes() for p in (root / "docs").rglob("*") if p.is_file()}
    assert first == second


def test_xss_escaped(tmp_path, monkeypatch):
    payload = '<script>alert("x")</script>'
    rows = [item(
        'query <b>"q"</b>',
        [("https://evil.com/?a=1&b=2", payload)],
        text=payload,
    )]
    root = setup_repo(tmp_path, {"2026-01-12": rows})
    run_build(root, monkeypatch)
    out = (root / "docs" / "questions.html").read_text()
    assert "<script>alert" not in out
    assert "&lt;script&gt;alert" in out
    assert '<b>"q"</b>' not in out and "&lt;b&gt;" in out  # query text is escaped too
    idx = (root / "docs" / "index.html").read_text()
    assert "evil.com" in idx
    # raw payload never passes through unescaped, even in JSON data files
    data = (root / "docs" / "data" / "latest.json").read_text()
    assert "<script>alert" not in data


def test_domain_hash_and_question_anchors(tmp_path, monkeypatch):
    rows = [item("How does a CD work?", [("https://a.com/1", "A")]),
            item("Is a CD safe?", [("https://a.com/2", "A")])]
    root = setup_repo(tmp_path, {"2026-01-12": rows})
    latest = run_build(root, monkeypatch)
    slugs = [h["slug"] for h in latest["domains"]["a.com"]]
    assert slugs == ["how-does-a-cd-work", "is-a-cd-safe"]
    q = (root / "docs" / "questions.html").read_text()
    for s in slugs:
        assert f'id="{s}"' in q


def test_real_fixture_top20(tmp_path, monkeypatch):
    if not (FIXTURE / "2026-11-29.json").exists():
        pytest.skip("fixture missing")
    rows = json.loads((FIXTURE / "2026-11-29.json").read_text())
    root = setup_repo(tmp_path, {"2026-11-29": rows})
    latest = run_build(root, monkeypatch)
    assert len(latest["stats"]) == 4
    assert latest["stats"]["domains"] >= 20
    idx = (root / "docs" / "index.html").read_text()
    body = idx.split("<tbody>")[1].split("</tbody>")[0]
    assert body.count("<tr>") == 20
    assert latest["stats"]["covered"] == 30
