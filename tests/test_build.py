"""Offline tests for scripts/build.py."""

import importlib.util
import json
import shutil
import tempfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
FIXTURE = REPO / "tests" / "fixtures"
BUILD = REPO / "scripts" / "build.py"

SITE = "https://krammer0.github.io/ai-overview-citations"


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


def _write(rows):
    fd = Path(tempfile.mkdtemp()) / "w.json"
    fd.write_text(json.dumps(rows), encoding="utf-8")
    return fd


def label_for(slug):
    return {"finance": "personal finance", "saas": "B2B SaaS"}.get(
        slug, slug.replace("-", " ").title()
    )


def setup_repo(tmp_path, verticals, tracked=30):
    """verticals: {slug: {week: rows}}."""
    root = tmp_path / "repo"
    root.mkdir(parents=True)
    (root / "scripts").mkdir()
    shutil.copy(BUILD, root / "scripts" / "build.py")
    entries = []
    for slug, weeks in verticals.items():
        entries.append({
            "slug": slug,
            "label": label_for(slug),
            "env": f"TASK_ID_{slug.upper()}",
        })
        (root / "data" / slug / "raw").mkdir(parents=True)
        (root / "data" / slug / "queries.txt").write_text(
            "\n".join(f"question {i}" for i in range(tracked)) + "\n",
            encoding="utf-8",
        )
        for name, rows in weeks.items():
            (root / "data" / slug / "raw" / f"{name}.json").write_text(
                json.dumps(rows), encoding="utf-8"
            )
    (root / "data" / "verticals.json").write_text(
        json.dumps(entries), encoding="utf-8"
    )
    return root


def patch_build(root, monkeypatch):
    monkeypatch.setattr(build, "ROOT", root)
    monkeypatch.setattr(build, "DATA_DIR", root / "data")
    monkeypatch.setattr(
        build, "VERTICALS_FILE", root / "data" / "verticals.json"
    )
    monkeypatch.setattr(build, "DOCS", root / "docs")


def run_build(root, monkeypatch):
    patch_build(root, monkeypatch)
    assert build.main() == 0
    return {
        slug: json.loads((root / "docs" / slug / "data" / "latest.json").read_text())
        for slug in _slugs(root)
    }


def _slugs(root):
    entries = json.loads((root / "data" / "verticals.json").read_text())
    return [e["slug"] for e in entries]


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
    root = setup_repo(tmp_path, {"finance": {"2026-01-05": w1, "2026-01-12": w2}})
    latest = run_build(root, monkeypatch)
    by_dom = {r["domain"]: r for r in latest["finance"]["ranking"]}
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
    root = setup_repo(tmp_path, {"finance": {"2026-01-12": rows}}, tracked=30)
    latest = run_build(root, monkeypatch)
    stats = latest["finance"]["stats"]
    assert stats["covered"] == 2
    assert stats["tracked"] == 30
    assert stats["domains"] == 2
    assert stats["avg_cites"] == 1.5
    docs = root / "docs"
    assert (docs / "index.html").exists()
    for name in ("index.html", "questions.html", "domain.html"):
        assert (docs / "finance" / name).exists()
    assert (docs / "sitemap.xml").exists()
    assert (docs / "robots.txt").exists()
    assert (docs / "finance" / "data" / "2026-01-12.json").exists()
    assert (docs / "finance" / "data" / "history.json").exists()
    q = (docs / "finance" / "questions.html").read_text()
    assert "…" in q  # excerpt truncated


def test_deterministic_rerun(tmp_path, monkeypatch):
    rows = [item("q1", [("https://a.com/1", "A")], text="hello world")]
    root = setup_repo(tmp_path, {"finance": {"2026-01-12": rows}})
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
    root = setup_repo(tmp_path, {"finance": {"2026-01-12": rows}})
    run_build(root, monkeypatch)
    out = (root / "docs" / "finance" / "questions.html").read_text()
    assert "<script>alert" not in out
    assert "&lt;script&gt;alert" in out
    assert '<b>"q"</b>' not in out and "&lt;b&gt;" in out  # query text is escaped too
    idx = (root / "docs" / "finance" / "index.html").read_text()
    assert "evil.com" in idx
    # raw payload never passes through unescaped, even in JSON data files
    data = (root / "docs" / "finance" / "data" / "latest.json").read_text()
    assert "<script>alert" not in data


def test_domain_hash_and_question_anchors(tmp_path, monkeypatch):
    rows = [item("How does a CD work?", [("https://a.com/1", "A")]),
            item("Is a CD safe?", [("https://a.com/2", "A")])]
    root = setup_repo(tmp_path, {"finance": {"2026-01-12": rows}})
    latest = run_build(root, monkeypatch)
    slugs = [h["slug"] for h in latest["finance"]["domains"]["a.com"]]
    assert slugs == ["how-does-a-cd-work", "is-a-cd-safe"]
    q = (root / "docs" / "finance" / "questions.html").read_text()
    for s in slugs:
        assert f'id="{s}"' in q


def test_real_fixture_top20(tmp_path, monkeypatch):
    rows = json.loads((FIXTURE / "finance" / "2026-11-29.json").read_text())
    root = setup_repo(tmp_path, {"finance": {"2026-11-29": rows}})
    latest = run_build(root, monkeypatch)
    assert len(latest["finance"]["stats"]) == 4
    assert latest["finance"]["stats"]["domains"] >= 20
    idx = (root / "docs" / "finance" / "index.html").read_text()
    body = idx.split("<tbody>")[1].split("</tbody>")[0]
    assert body.count("<tr>") == 20
    assert latest["finance"]["stats"]["covered"] == 30


def test_real_fixture_saas_top20(tmp_path, monkeypatch):
    rows = json.loads((FIXTURE / "saas" / "2026-11-29.json").read_text())
    root = setup_repo(tmp_path, {"saas": {"2026-11-29": rows}})
    latest = run_build(root, monkeypatch)
    assert latest["saas"]["stats"]["domains"] >= 20
    idx = (root / "docs" / "saas" / "index.html").read_text()
    body = idx.split("<tbody>")[1].split("</tbody>")[0]
    assert body.count("<tr>") == 20
    assert latest["saas"]["stats"]["covered"] == 30


# --------------------------------------------------------------- multi-domain


def _hub_root(tmp_path):
    finance = json.loads((FIXTURE / "finance" / "2026-11-29.json").read_text())
    saas = json.loads((FIXTURE / "saas" / "2026-11-29.json").read_text())
    return setup_repo(tmp_path, {
        "finance": {"2026-11-29": finance},
        "saas": {"2026-11-29": saas},
    })


def test_hub_has_both_vertical_sections(tmp_path, monkeypatch):
    root = _hub_root(tmp_path)
    run_build(root, monkeypatch)
    idx = (root / "docs" / "index.html").read_text()
    assert "<h2>personal finance" in idx
    assert "<h2>B2B SaaS" in idx
    bodies = idx.split("<tbody>")
    # the first two tbody blocks are the two vertical tables (cross section follows)
    fin = bodies[1].split("</tbody>")[0]
    saas = bodies[2].split("</tbody>")[0]
    assert fin.count("<tr>") == 10
    assert saas.count("<tr>") == 10
    assert "youtube.com" in fin.split("<tr>")[1]
    assert ">20<" in fin.split("<tr>")[1]
    assert "youtube.com" in saas.split("<tr>")[1]
    assert ">23<" in saas.split("<tr>")[1]


def test_hub_section_links(tmp_path, monkeypatch):
    root = _hub_root(tmp_path)
    run_build(root, monkeypatch)
    idx = (root / "docs" / "index.html").read_text()
    for needle in (
        "finance/domain.html#youtube.com",
        "saas/domain.html#youtube.com",
        "finance/index.html",
        "saas/index.html",
    ):
        assert needle in idx


def test_hub_stats_line(tmp_path, monkeypatch):
    root = _hub_root(tmp_path)
    run_build(root, monkeypatch)
    idx = (root / "docs" / "index.html").read_text()
    fin = idx.split("<h2>personal finance")[1].split("<h2>B2B SaaS")[0]
    saas = idx.split("<h2>B2B SaaS")[1].split("<h2>Cited across topics")[0]
    for needle in (">30<", ">119<", ">8.97<"):
        assert needle in fin
    for needle in (">30<", ">138<", ">11.87<"):
        assert needle in saas
    # the hub stats line omits the covered/tracked item
    assert "of tracked questions" not in fin


def test_cross_topic_members_and_order():
    rows = build.cross_topic_rows({
        "a": {"alpha.com": 1, "beta.com": 2, "gamma.com": 3},
        "b": {"alpha.com": 2, "beta.com": 1, "delta.com": 1},
    })
    assert [r["domain"] for r in rows] == ["alpha.com", "beta.com"]
    assert rows[0]["ranks"] == {"a": 1, "b": 2}
    assert rows[1]["ranks"] == {"a": 2, "b": 1}


def test_cross_topic_excludes_domain_missing_from_one_vertical():
    rows = build.cross_topic_rows({
        "a": {"alpha.com": 1, "beta.com": 2},
        "b": {"alpha.com": 1},
    })
    assert [r["domain"] for r in rows] == ["alpha.com"]


def test_cross_topic_excludes_rank_below_20():
    a = {f"d{i:02d}.com": i for i in range(1, 22)}
    b = {f"d{i:02d}.com": i for i in range(1, 22)}
    # prune to top 20 as the caller does
    a_top = {d: r for d, r in a.items() if r <= 20}
    rows = build.cross_topic_rows({"a": a_top, "b": b})
    assert "d21.com" not in [r["domain"] for r in rows]
    assert "d20.com" in [r["domain"] for r in rows]


def test_no_cross_topic_section_with_single_vertical(tmp_path, monkeypatch):
    rows = [item("q1", [("https://a.com/1", "A")])]
    root = setup_repo(tmp_path, {"finance": {"2026-01-12": rows}})
    run_build(root, monkeypatch)
    idx = (root / "docs" / "index.html").read_text()
    assert "Cited across topics" not in idx
    assert (root / "docs" / "finance" / "index.html").exists()


def test_cross_topic_on_real_fixtures(tmp_path, monkeypatch):
    root = _hub_root(tmp_path)
    run_build(root, monkeypatch)
    idx = (root / "docs" / "index.html").read_text()
    cross = idx.split("<h2>Cited across topics</h2>")[1]
    body = cross.split("<tbody>")[1].split("</tbody>")[0]
    assert body.count("<tr>") == 2
    first_row = "<tr>" + body.split("<tr>")[1]
    assert first_row.startswith(
        '<tr><td><a href="finance/domain.html#youtube.com">youtube.com</a></td>'
        '<td class="num">1</td><td class="num">1</td>'
    )
    assert "reddit.com" in body.split("<tr>")[2]


def test_change_compares_within_vertical_only(tmp_path, monkeypatch):
    fin_w1 = [item("q1", [("https://a.com/1", "A"), ("https://b.com/2", "B")]),
              item("q2", [("https://a.com/1", "A")])]
    fin_w2 = [item("q1", [("https://b.com/1", "B"), ("https://a.com/2", "A")]),
              item("q2", [("https://b.com/1", "B")])]
    saas_w1 = [item("q1", [("https://a.com/1", "A")])]
    root = setup_repo(tmp_path, {
        "finance": {"2026-01-05": fin_w1, "2026-01-12": fin_w2},
        "saas": {"2026-01-12": saas_w1},
    })
    latest = run_build(root, monkeypatch)
    fin = {r["domain"]: r for r in latest["finance"]["ranking"]}
    assert fin["a.com"]["change"] == "down1"
    assert fin["b.com"]["change"] == "up1"
    # every saas row is "new": the finance history must not leak across
    assert all(r["change"] == "new" for r in latest["saas"]["ranking"])


def test_week_labels_independent_per_vertical(tmp_path, monkeypatch):
    a = [item("q1", [("https://a.com/1", "A")])]
    root = setup_repo(tmp_path, {
        "finance": {"2026-11-22": a, "2026-11-29": a},
        "saas": {"2026-11-22": a},
    })
    run_build(root, monkeypatch)
    fin = (root / "docs" / "finance" / "index.html").read_text()
    saas = (root / "docs" / "saas" / "index.html").read_text()
    assert "2026-11-29" in fin
    assert "2026-11-22" in saas and "2026-11-29" not in saas
    idx = (root / "docs" / "index.html").read_text()
    assert "week of 2026-11-29" in idx
    assert "week of 2026-11-22" in idx


def test_skip_vertical_without_data(tmp_path, monkeypatch, capsys):
    rows = [item("q1", [("https://a.com/1", "A")])]
    root = setup_repo(tmp_path, {
        "finance": {"2026-01-12": rows},
        "saas": {},
    })
    patch_build(root, monkeypatch)
    assert build.main() == 0
    captured = capsys.readouterr()
    assert "skip saas: no data" in captured.err
    assert not (root / "docs" / "saas").exists()
    idx = (root / "docs" / "index.html").read_text()
    assert "<h2>personal finance" in idx
    assert "B2B SaaS" not in idx
    assert "Cited across topics" not in idx


def test_exit_1_when_all_verticals_empty(tmp_path, monkeypatch, capsys):
    root = setup_repo(tmp_path, {"finance": {}, "saas": {}})
    patch_build(root, monkeypatch)
    assert build.main() == 1
    captured = capsys.readouterr()
    assert "skip finance: no data" in captured.err
    assert "skip saas: no data" in captured.err
    assert not (root / "docs").exists()


def test_empty_docs_kept_when_no_data(tmp_path, monkeypatch):
    root = setup_repo(tmp_path, {"finance": {}})
    docs = root / "docs"
    docs.mkdir()
    (docs / "index.html").write_text("KEEP", encoding="utf-8")
    patch_build(root, monkeypatch)
    assert build.main() == 1
    assert (docs / "index.html").read_text() == "KEEP"


def test_bad_verticals_json(tmp_path, monkeypatch, capsys):
    root = setup_repo(tmp_path, {"finance": {}})
    (root / "data" / "verticals.json").write_text("not json", encoding="utf-8")
    patch_build(root, monkeypatch)
    assert build.main() == 1
    assert "bad verticals.json" in capsys.readouterr().err


def test_empty_verticals_array(tmp_path, monkeypatch, capsys):
    root = setup_repo(tmp_path, {"finance": {}})
    (root / "data" / "verticals.json").write_text("[]", encoding="utf-8")
    patch_build(root, monkeypatch)
    assert build.main() == 1
    assert "bad verticals.json" in capsys.readouterr().err


def test_unknown_vertical_label_in_pages(tmp_path, monkeypatch):
    rows = [item("q1", [("https://a.com/1", "A")])]
    root = setup_repo(tmp_path, {"x": {"2026-01-12": rows}})
    entries = json.loads((root / "data" / "verticals.json").read_text())
    entries[0]["label"] = "Widgets"
    (root / "data" / "verticals.json").write_text(json.dumps(entries),
                                                  encoding="utf-8")
    run_build(root, monkeypatch)
    page = (root / "docs" / "x" / "index.html").read_text()
    assert "Widgets" in page


def test_redirect_pages_target_and_canonical(tmp_path, monkeypatch):
    rows = [item("q1", [("https://a.com/1", "A")])]
    root = setup_repo(tmp_path, {"finance": {"2026-01-12": rows}})
    run_build(root, monkeypatch)
    q = (root / "docs" / "questions.html").read_text()
    assert 'http-equiv="refresh"' in q
    assert 'content="0; url=finance/questions.html"' in q
    assert f'rel="canonical" href="{SITE}/finance/questions.html"' in q
    assert '<a href="finance/questions.html">' in q
    assert "location.hash" not in q
    d = (root / "docs" / "domain.html").read_text()
    assert 'content="0; url=finance/domain.html"' in d
    assert f'rel="canonical" href="{SITE}/finance/domain.html"' in d
    assert "location.hash" in d
    # the hash-preserving script runs before the meta refresh
    assert d.index("location.hash") < d.index("http-equiv=\"refresh\"")


def test_sitemap_lists_home_and_each_vertical(tmp_path, monkeypatch):
    root = _hub_root(tmp_path)
    run_build(root, monkeypatch)
    xml = (root / "docs" / "sitemap.xml").read_text()
    assert xml.count("<loc>") == 7
    for u in ("index.html", "finance/index.html", "finance/questions.html",
              "finance/domain.html", "saas/index.html", "saas/questions.html",
              "saas/domain.html"):
        assert f"{SITE}/{u}" in xml
    assert f"{SITE}/questions.html" not in xml
    assert f"{SITE}/domain.html" not in xml


def test_utm_campaign_per_page(tmp_path, monkeypatch):
    root = _hub_root(tmp_path)
    run_build(root, monkeypatch)
    hub = (root / "docs" / "index.html").read_text()
    fin = (root / "docs" / "finance" / "index.html").read_text()
    saas = (root / "docs" / "saas" / "index.html").read_text()
    assert "utm_campaign=hub" in hub
    assert "utm_campaign=finance" in fin
    assert "utm_campaign=saas" in saas
    assert "utm_campaign=hub" not in fin
    assert "utm_campaign=hub" not in saas


def test_vertical_nav_links(tmp_path, monkeypatch):
    rows = [item("q1", [("https://a.com/1", "A")])]
    root = setup_repo(tmp_path, {"finance": {"2026-01-12": rows}})
    run_build(root, monkeypatch)
    for name in ("index.html", "questions.html", "domain.html"):
        page = (root / "docs" / "finance" / name).read_text()
        assert 'href="../index.html"' in page
        for rel in ("index.html", "questions.html", "domain.html"):
            assert f'href="{rel}"' in page


def test_old_docs_data_dir_removed(tmp_path, monkeypatch):
    rows = [item("q1", [("https://a.com/1", "A")])]
    root = setup_repo(tmp_path, {"finance": {"2026-01-12": rows}})
    stale = root / "docs" / "data"
    stale.mkdir(parents=True)
    (stale / "latest.json").write_text("STALE", encoding="utf-8")
    run_build(root, monkeypatch)
    assert not stale.exists()


def test_deterministic_multi_vertical_rerun(tmp_path, monkeypatch):
    a1 = [item("q1", [("https://a.com/1", "A"), ("https://b.com/2", "B")])]
    a2 = [item("q1", [("https://b.com/1", "B"), ("https://a.com/2", "A")])]
    root = setup_repo(tmp_path, {
        "finance": {"2026-01-05": a1, "2026-01-12": a2},
        "saas": {"2026-01-05": a1, "2026-01-12": a2},
    })
    run_build(root, monkeypatch)
    first = {p: p.read_bytes() for p in (root / "docs").rglob("*") if p.is_file()}
    run_build(root, monkeypatch)
    second = {p: p.read_bytes() for p in (root / "docs").rglob("*") if p.is_file()}
    assert first == second


def test_build_outputs_count(tmp_path, monkeypatch):
    root = _hub_root(tmp_path)
    run_build(root, monkeypatch)
    files = [p for p in (root / "docs").rglob("*") if p.is_file()]
    assert len(files) == 17
