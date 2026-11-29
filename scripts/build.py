#!/usr/bin/env python3
"""Build the static AI Overview citation leaderboard into docs/.

Reads data/verticals.json plus data/<slug>/raw/*.json and
data/<slug>/queries.txt for every vertical. Rebuilds docs/ from scratch.
Standard library only.

Outputs are deterministic: the week label comes from the raw file name and no
timestamps are written, so two runs on the same input give byte-equal files.
"""

import html
import json
import shutil
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
VERTICALS_FILE = DATA_DIR / "verticals.json"
DOCS = ROOT / "docs"
SITE = "https://krammer0.github.io/ai-overview-citations"
ACTOR_BASE = "https://apify.com/krammer/google-ai-overview-scraper"
ACTOR_PARAMS = "?utm_source=aio-leaderboard&utm_medium=pages&utm_campaign={}"
MCP_CMD = (
    'claude mcp add --transport http aio '
    '"https://mcp.apify.com/?tools=krammer/google-ai-overview-scraper"'
)
TOP_N = 20
HOME_TITLE = (
    "Which sites does Google AI Overview cite? Weekly leaderboards by topic"
)
REDIRECT_SLUG = "finance"


def norm_domain(url):
    """Return the lower-case hostname without a leading 'www.', or None."""
    if not url:
        return None
    try:
        host = urlsplit(url).hostname
    except ValueError:
        return None
    if not host:
        return None
    host = host.lower()
    if host.startswith("www."):
        host = host[4:]
    return host or None


def load_week(path):
    rows = json.loads(path.read_text(encoding="utf-8"))
    questions = []
    for row in rows:
        cites = []
        for idx, src in enumerate(row.get("sources") or []):
            dom = norm_domain(src.get("url"))
            if dom is None:
                continue
            cites.append(
                {
                    "position": idx + 1,
                    "domain": dom,
                    "title": src.get("title") or "",
                    "url": src.get("url") or "",
                }
            )
        questions.append(
            {
                "query": row.get("query") or "",
                "text": row.get("text") or "",
                "citations": cites,
            }
        )
    return questions


def rank_week(questions):
    """Return the week's ranking rows, sorted per the brief."""
    counts = {}
    best = {}
    for q in questions:
        seen = {}
        for c in q["citations"]:
            dom = c["domain"]
            if dom not in seen or c["position"] < seen[dom]:
                seen[dom] = c["position"]
        for dom, pos in seen.items():
            counts[dom] = counts.get(dom, 0) + 1
            best.setdefault(dom, []).append(pos)
    rows = [
        {
            "domain": dom,
            "questions": counts[dom],
            "avg_best_position": round(sum(best[dom]) / len(best[dom]), 2),
        }
        for dom in counts
    ]
    rows.sort(key=lambda r: (-r["questions"], r["avg_best_position"], r["domain"]))
    for i, r in enumerate(rows):
        r["rank"] = i + 1
    return rows


def apply_changes(ranking, prev_ranking):
    prev = {r["domain"]: r["rank"] for r in (prev_ranking or [])}
    for r in ranking:
        old = prev.get(r["domain"])
        if not prev_ranking:
            r["prev_rank"] = None
            r["change"] = "new"
        elif old is None:
            r["prev_rank"] = None
            r["change"] = "new"
        elif old > r["rank"]:
            r["prev_rank"] = old
            r["change"] = f"up{old - r['rank']}"
        elif old < r["rank"]:
            r["prev_rank"] = old
            r["change"] = f"down{r['rank'] - old}"
        else:
            r["prev_rank"] = old
            r["change"] = "same"


def change_label(change):
    if change == "new":
        return "new"
    if change == "same":
        return "="
    if change.startswith("up"):
        return "↑" + change[2:]
    if change.startswith("down"):
        return "↓" + change[4:]
    return change


def fmt_pos(value):
    return f"{value:.2f}"


# ------------------------------------------------------------------ verticals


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


def vertical_paths(v):
    return {
        "queries": DATA_DIR / v["slug"] / "queries.txt",
        "raw": DATA_DIR / v["slug"] / "raw",
        "docs": DOCS / v["slug"],
    }


def count_tracked(path):
    if not path.exists():
        return 0
    return sum(1 for line in path.read_text(encoding="utf-8").splitlines()
               if line.strip())


def actor_url(campaign):
    return ACTOR_BASE + ACTOR_PARAMS.format(campaign)


def vertical_nav():
    return (
        '<nav><a href="../index.html">Home</a>'
        '<a href="index.html">Leaderboard</a>'
        '<a href="questions.html">Questions</a>'
        '<a href="domain.html">By domain</a></nav>'
    )


def hub_nav(verticals_data):
    links = "".join(
        f'<a href="{html.escape(v["slug"])}/index.html">'
        f'{html.escape(v["label"])}</a>'
        for v in verticals_data
    )
    return f"<nav>{links}</nav>"


def footer_html(campaign):
    return (
        "<footer>\n<h2>Run it yourself</h2>\n"
        "<p>This leaderboard is built from a public Apify actor that scrapes "
        f'Google AI Overviews. Run it on your own questions: '
        f'<a href="{html.escape(actor_url(campaign))}" rel="nofollow">'
        "krammer/google-ai-overview-scraper on Apify</a>.</p>\n"
        "<p>Or add it as an MCP tool to Claude Code:</p>\n"
        f"<code>{html.escape(MCP_CMD)}</code>\n"
        "<p>Code is MIT licensed. Data in the repo&#x27;s data/ folder is CC BY 4.0.</p>\n"
        "</footer>"
    )


def page(title, description, body, canonical, nav, campaign):
    return (
        "<!doctype html>\n"
        '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{html.escape(title)}</title>\n"
        f'<meta name="description" content="{html.escape(description)}">\n'
        f'<link rel="canonical" href="{html.escape(canonical)}">\n'
        '<meta property="og:title" content="' + html.escape(title) + '">\n'
        '<meta property="og:description" content="' + html.escape(description) + '">\n'
        '<meta property="og:type" content="website">\n'
        f"<style>\n{STYLE}</style>\n</head>\n<body>\n<main>\n"
        f"{nav}\n{body}\n{footer_html(campaign)}\n</main>\n</body>\n</html>\n"
    )


def stats_html(stats):
    return (
        '<ul class="stats">\n'
        f'<li><b>{stats["covered"]}</b>questions with an AI Overview</li>\n'
        f'<li><b>{stats["covered"]}/{stats["tracked"]}</b>of tracked questions</li>\n'
        f'<li><b>{stats["domains"]}</b>distinct domains cited</li>\n'
        f'<li><b>{stats["avg_cites"]}</b>citations per question (avg)</li>\n'
        "</ul>"
    )


def hub_stats_html(stats):
    return (
        '<ul class="stats">\n'
        f'<li><b>{stats["covered"]}</b>questions with an AI Overview</li>\n'
        f'<li><b>{stats["domains"]}</b>distinct domains cited</li>\n'
        f'<li><b>{stats["avg_cites"]}</b>citations per question (avg)</li>\n'
        "</ul>"
    )


def excerpt(text, limit=300):
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def slug(text):
    """Stable anchor id for a question (ASCII alphanumerics plus dashes)."""
    out = []
    for ch in text.lower():
        if ch.isalnum() and ch.isascii():
            out.append(ch)
        elif out and out[-1] != "-":
            out.append("-")
    return "".join(out).strip("-") or "question"


# ---------------------------------------------------------------- HTML parts

STYLE = """\
:root{--fg:#1b1d21;--muted:#5d6470;--line:#e2e5ea;--bg:#fdfdfc;--accent:#0b62d6}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);
 font:16px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
main{max-width:52rem;margin:0 auto;padding:1.5rem 1rem 3rem}
h1{font-size:1.55rem;line-height:1.25;margin:.2rem 0 .4rem}
h2{font-size:1.15rem;margin:2rem 0 .6rem}
p.lede,.muted{color:var(--muted);margin:.2rem 0}
nav a{margin-right:1rem}
a{color:var(--accent)}
table{border-collapse:collapse;width:100%;font-size:.95rem}
th,td{text-align:left;padding:.45rem .5rem;border-bottom:1px solid var(--line)}
th{font-weight:600;color:var(--muted);font-size:.85rem;text-transform:uppercase;
 letter-spacing:.03em}
.num{text-align:right;font-variant-numeric:tabular-nums}
.stats{display:flex;flex-wrap:wrap;gap:.6rem;padding:0;list-style:none;margin:.9rem 0}
.stats li{background:var(--bg);border:1px solid var(--line);border-radius:6px;
 padding:.5rem .8rem;font-size:.9rem}
.stats b{display:block;font-size:1.25rem}
.question{border-top:1px solid var(--line);padding:1.1rem 0}
.question h2{font-size:1.05rem;margin:.1rem 0 .4rem}
.summary{color:var(--muted);font-size:.95rem;margin:.2rem 0 .6rem}
ol.cites{margin:.2rem 0 0;padding-left:1.4rem;font-size:.92rem}
ol.cites li{margin:.15rem 0}
footer{margin-top:3rem;border-top:1px solid var(--line);padding-top:1rem;
 font-size:.9rem;color:var(--muted)}
footer code{display:block;background:#f2f4f7;border:1px solid var(--line);
 border-radius:6px;padding:.55rem .7rem;margin:.5rem 0;overflow-x:auto;
 white-space:nowrap;color:var(--fg)}
input[type=search]{font:inherit;padding:.55rem .7rem;border:1px solid var(--line);
 border-radius:6px;width:100%;max-width:24rem;background:#fff}
@media(max-width:34rem){th,td{padding:.4rem .3rem}
 .hide-sm{display:none}}
"""


def build_vertical_index(week, weekdata, v):
    stats = weekdata["stats"]
    rows = weekdata["ranking"][:TOP_N]
    label = html.escape(v["label"])
    out = [
        f'<h1>Which sites does Google AI Overview cite for {label} '
        f"questions?</h1>",
        f'<p class="lede">Weekly leaderboard for the week of '
        f"{html.escape(week)} (UTC). AI Overviews collected from Google "
        f"search results for a fixed set of {stats['tracked']} {label} "
        f"questions.</p>",
        stats_html(stats),
        f"<h2>Top {min(TOP_N, len(rows))} cited domains</h2>",
        "<table>",
        "<thead><tr><th class=\"num\">Rank</th><th>Domain</th>"
        '<th class="num">Questions</th><th class="num">Avg best position</th>'
        '<th class="num">Change</th></tr></thead>',
        "<tbody>",
    ]
    for r in rows:
        dom = html.escape(r["domain"])
        out.append(
            f'<tr><td class="num">{r["rank"]}</td>'
            f'<td><a href="domain.html#{dom}">{dom}</a></td>'
            f'<td class="num">{r["questions"]}</td>'
            f'<td class="num">{fmt_pos(r["avg_best_position"])}</td>'
            f'<td class="num">{html.escape(change_label(r["change"]))}</td></tr>'
        )
    out.append("</tbody>\n</table>")
    out.append(
        '<p class="muted">Questions = number of questions that cite the domain '
        "at least once. Avg best position = mean of the domain's best citation "
        "position per question. Change compares with the previous week.</p>"
    )
    return page(
        f"Which sites does Google AI Overview cite for {v['label']} "
        "questions? (weekly)",
        "Weekly ranking of the domains Google AI Overview cites for "
        f"{stats['tracked']} {v['label']} questions. Updated every Monday.",
        "\n".join(out),
        f"{SITE}/{v['slug']}/index.html",
        vertical_nav(),
        v["slug"],
    )


def build_vertical_questions(week, weekdata, v):
    stats = weekdata["stats"]
    out = [
        "<h1>Questions and their cited sources</h1>",
        f'<p class="lede">Every tracked question for the week of '
        f"{html.escape(week)}, with the first 300 characters of the AI Overview "
        "and the sources it cited, in Google's display order.</p>",
        stats_html(stats),
    ]
    for q in weekdata["questions"]:
        cites = q["citations"]
        items = []
        for c in cites:
            url = html.escape(c["url"])
            title = html.escape(c["title"] or c["domain"])
            items.append(
                f'<li>{c["position"]}. <a href="{url}" rel="nofollow">{title}</a> '
                f'<span class="muted">({html.escape(c["domain"])})</span></li>'
            )
        body = "\n".join(items) if items else "<li>No usable sources.</li>"
        out.append(
            '<section class="question" id="' + html.escape(slug(q["query"])) + '">'
            f'<h2>{html.escape(q["query"])}</h2>'
            f'<p class="summary">{html.escape(excerpt(q["text"]))}</p>'
            f'<ol class="cites">\n{body}\n</ol></section>'
        )
    return page(
        f"Google AI Overview sources for {v['label']} questions (weekly)",
        f"Each {v['label']} question, a short AI Overview summary, and the "
        "cited sources in display order.",
        "\n".join(out),
        f"{SITE}/{v['slug']}/questions.html",
        vertical_nav(),
        v["slug"],
    )


DOMAIN_JS = """\
(function(){
  var input = document.getElementById('q');
  var out = document.getElementById('out');
  var data = null;
  function esc(s){ return String(s).replace(/[&<>"']/g, function(c){
    return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]; }); }
  function render(){
    var q = input.value.trim().toLowerCase().replace(/^https?:\\/\\//,'')
      .replace(/^www\\./,'').replace(/\\/.*$/,'');
    if(!data){ out.textContent = 'Loading…'; return; }
    if(!q){ out.textContent = ''; return; }
    var hits = data.domains[q];
    if(!hits){ out.textContent = 'No citations for "' + q + '" in the week of '
      + data.week + '.'; return; }
    var h = '<h2>' + esc(q) + ' — cited by ' + hits.length + ' question'
      + (hits.length === 1 ? '' : 's') + '</h2><ul>';
    hits.forEach(function(hit){
      h += '<li><a href="questions.html#' + esc(hit.slug) + '">'
        + esc(hit.query) + '</a>'
        + ' — position ' + esc(hit.position.join(', ')) + '</li>';
    });
    out.innerHTML = h + '</ul>';
  }
  fetch('data/latest.json').then(function(r){ return r.json(); })
    .then(function(d){ data = d; render(); })
    .catch(function(){ out.textContent = 'Could not load data/latest.json.'; });
  input.addEventListener('input', render);
  if (location.hash.length > 1) {
    var seed = decodeURIComponent(location.hash.slice(1));
    if (seed) { input.value = seed; }
  }
  render();
})();
"""


def build_vertical_domain(week, weekdata, v):
    body = (
        "<h1>Which questions cite a domain?</h1>\n"
        f'<p class="lede">Type a domain (for example <code>fidelity.com</code>) '
        f"to see which questions cited it in the week of {html.escape(week)} "
        "and at which positions. Data loads from <code>data/latest.json</code>; "
        "nothing leaves your browser.</p>\n"
        '<label for="q" class="muted">Domain</label><br>\n'
        '<input id="q" type="search" placeholder="fidelity.com" '
        'autocomplete="off" spellcheck="false">\n'
        '<div id="out" aria-live="polite"></div>\n'
        f"<script>\n{DOMAIN_JS}</script>"
    )
    return page(
        f"Look up a domain in Google AI Overview citations for {v['label']}",
        f"See which {v['label']} questions cited a given domain in Google "
        "AI Overviews, and at which positions.",
        body,
        f"{SITE}/{v['slug']}/domain.html",
        vertical_nav(),
        v["slug"],
    )


def cross_topic_rows(per_vertical_top20):
    """Domains ranked in the top 20 of every vertical, ordered by rank sum."""
    slugs = sorted(per_vertical_top20)
    if len(slugs) < 2:
        return []
    first = per_vertical_top20[slugs[0]]
    rows = []
    for domain in sorted(first):
        if not all(domain in per_vertical_top20[s] for s in slugs):
            continue
        ranks = {s: per_vertical_top20[s][domain] for s in slugs}
        rows.append({
            "domain": domain,
            "ranks": ranks,
            "total": sum(ranks.values()),
        })
    rows.sort(key=lambda r: (r["total"], r["domain"]))
    return rows


def build_hub(verticals_data):
    out = [f"<h1>{html.escape(HOME_TITLE)}</h1>"]
    for entry in verticals_data:
        v = entry["vertical"]
        stats = entry["stats"]
        rows = entry["ranking"][:10]
        label = html.escape(v["label"])
        out.append(
            f'<h2>{label} <span class="muted">week of '
            f'{html.escape(entry["week"])}</span></h2>'
        )
        out.append(hub_stats_html(stats))
        out.append("<table>")
        out.append(
            '<thead><tr><th class="num">Rank</th><th>Domain</th>'
            '<th class="num">Questions</th></tr></thead>'
        )
        out.append("<tbody>")
        for r in rows:
            dom = html.escape(r["domain"])
            out.append(
                f'<tr><td class="num">{r["rank"]}</td>'
                f'<td><a href="{html.escape(v["slug"])}/domain.html#{dom}">'
                f'{dom}</a></td>'
                f'<td class="num">{r["questions"]}</td></tr>'
            )
        out.append("</tbody>\n</table>")
        out.append(
            f'<p><a href="{html.escape(v["slug"])}/index.html">'
            "Full leaderboard</a></p>"
        )

    per_vertical_top20 = {
        entry["vertical"]["slug"]: {
            r["domain"]: r["rank"] for r in entry["ranking"][:TOP_N]
        }
        for entry in verticals_data
    }
    cross = cross_topic_rows(per_vertical_top20)
    if cross:
        link_slug = verticals_data[0]["vertical"]["slug"]
        out.append("<h2>Cited across topics</h2>")
        out.append("<table>")
        heads = "".join(
            f"<th>{html.escape(entry['vertical']['label'])}</th>"
            for entry in verticals_data
        )
        out.append(f"<thead><tr><th>Domain</th>{heads}</tr></thead>")
        out.append("<tbody>")
        for row in cross:
            dom = html.escape(row["domain"])
            cells = "".join(
                f'<td class="num">{row["ranks"][entry["vertical"]["slug"]]}</td>'
                for entry in verticals_data
            )
            out.append(
                f'<tr><td><a href="{html.escape(link_slug)}/domain.html#{dom}">'
                f'{dom}</a></td>{cells}</tr>'
            )
        out.append("</tbody>\n</table>")
        out.append(
            '<p class="muted">Domains ranked in the top 20 of every topic, '
            "ordered by the sum of their ranks.</p>"
        )

    return page(
        HOME_TITLE,
        "Weekly rankings of the domains Google AI Overview cites, by topic. "
        "Updated every Monday.",
        "\n".join(out),
        f"{SITE}/index.html",
        hub_nav([e["vertical"] for e in verticals_data]),
        "hub",
    )


def build_redirect(target_name, keep_hash):
    target = f"{REDIRECT_SLUG}/{target_name}"
    canonical = f"{SITE}/{target}"
    lines = [
        "<!doctype html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f'<link rel="canonical" href="{html.escape(canonical)}">',
    ]
    if keep_hash:
        lines.append(
            f'<script>if(location.hash)location.replace("{target}"'
            "+location.hash);</script>"
        )
    lines.append(f'<meta http-equiv="refresh" content="0; url={target}">')
    lines.append("</head>")
    lines.append("<body>")
    lines.append(
        f'<p>This page moved. <a href="{target}">Continue to '
        f"{html.escape(target)}</a>.</p>"
    )
    lines.append("</body>")
    lines.append("</html>")
    return "\n".join(lines) + "\n"


def build_sitemap(slugs):
    urls = ["index.html"]
    for s in slugs:
        for name in ("index.html", "questions.html", "domain.html"):
            urls.append(f"{s}/{name}")
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for u in urls:
        lines.append(f"  <url><loc>{SITE}/{u}</loc></url>")
    lines.append("</urlset>")
    return "\n".join(lines) + "\n"


ROBOTS = (
    "User-agent: *\nAllow: /\n\n"
    f"Sitemap: {SITE}/sitemap.xml\n"
)


def build_vertical(v, raw_files):
    """Build one vertical. Return its summary dict."""
    paths = vertical_paths(v)
    tracked = count_tracked(paths["queries"])

    weeks = {}
    history = {}
    prev_ranking = None
    for path in raw_files:
        week = path.stem
        questions = load_week(path)
        ranking = rank_week(questions)
        apply_changes(ranking, prev_ranking)
        total_cites = sum(len(q["citations"]) for q in questions)
        stats = {
            "covered": len(questions),
            "tracked": tracked,
            "domains": len(ranking),
            "avg_cites": round(total_cites / len(questions), 2) if questions else 0,
        }
        weeks[week] = {"week": week, "stats": stats, "ranking": ranking,
                       "questions": questions}
        history[week] = {r["domain"]: r["questions"] for r in ranking}
        prev_ranking = ranking

    latest_week = max(weeks)
    latest = weeks[latest_week]

    docs_dir = paths["docs"]
    (docs_dir / "data").mkdir(parents=True, exist_ok=True)

    (docs_dir / "index.html").write_text(
        build_vertical_index(latest_week, latest, v), encoding="utf-8"
    )
    (docs_dir / "questions.html").write_text(
        build_vertical_questions(latest_week, latest, v), encoding="utf-8"
    )
    (docs_dir / "domain.html").write_text(
        build_vertical_domain(latest_week, latest, v), encoding="utf-8"
    )

    latest_json = {
        "week": latest_week,
        "stats": latest["stats"],
        "ranking": latest["ranking"],
        "questions": [
            {"query": q["query"],
             "slug": slug(q["query"]),
             "citations": [{"position": c["position"], "domain": c["domain"],
                            "title": c["title"], "url": c["url"]}
                           for c in q["citations"]]}
            for q in latest["questions"]
        ],
        "domains": {},
    }
    index = {}
    for q in latest["questions"]:
        for c in q["citations"]:
            index.setdefault(c["domain"], []).append(
                {"query": q["query"], "position": [c["position"]]}
            )
    for dom in sorted(index):
        merged = {}
        for hit in index[dom]:
            merged.setdefault(hit["query"], []).extend(hit["position"])
        latest_json["domains"][dom] = [
            {"query": q, "slug": slug(q), "position": sorted(p)}
            for q, p in sorted(merged.items())
        ]

    def dump(name, obj):
        # Escape "<" as < so no data file can ever carry a live
        # "<script>" sequence; this stays valid JSON with identical values.
        text = json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=True)
        text = text.replace("<", "\\u003c")
        (docs_dir / "data" / name).write_text(text + "\n", encoding="utf-8")

    dump("latest.json", latest_json)
    for week in sorted(weeks):
        dump(f"{week}.json", weeks[week])
    dump("history.json", history)

    return {
        "vertical": v,
        "week": latest_week,
        "stats": latest["stats"],
        "ranking": latest["ranking"],
    }


# --------------------------------------------------------------------- main


def main():
    try:
        verticals = load_verticals()
    except (ValueError, OSError) as exc:
        print(f"bad verticals.json: {exc}", file=sys.stderr)
        return 1

    with_data = []
    for v in verticals:
        raw_files = sorted(vertical_paths(v)["raw"].glob("*.json"))
        if not raw_files:
            print(f"skip {v['slug']}: no data", file=sys.stderr)
            continue
        with_data.append((v, raw_files))

    if not with_data:
        print("no data for any vertical", file=sys.stderr)
        return 1

    if DOCS.exists():
        shutil.rmtree(DOCS)
    DOCS.mkdir(parents=True)

    built = [build_vertical(v, raw_files) for v, raw_files in with_data]

    (DOCS / "index.html").write_text(build_hub(built), encoding="utf-8")
    (DOCS / "questions.html").write_text(
        build_redirect("questions.html", keep_hash=False), encoding="utf-8"
    )
    (DOCS / "domain.html").write_text(
        build_redirect("domain.html", keep_hash=True), encoding="utf-8"
    )
    (DOCS / "sitemap.xml").write_text(
        build_sitemap([e["vertical"]["slug"] for e in built]), encoding="utf-8"
    )
    (DOCS / "robots.txt").write_text(ROBOTS, encoding="utf-8")

    latest = ", ".join(f"{e['vertical']['slug']} {e['week']}" for e in built)
    print(f"built {len(built)} vertical(s); latest {latest}; "
          f"{sum(e['stats']['domains'] for e in built)} domains")
    return 0


if __name__ == "__main__":
    sys.exit(main())
