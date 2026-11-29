#!/usr/bin/env python3
"""Build the static AI Overview citation leaderboard into docs/.

Reads every week in data/raw/*.json plus data/queries.txt (the total number
of tracked questions). Rebuilds docs/ from scratch. Standard library only.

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
RAW_DIR = ROOT / "data" / "raw"
QUERIES_FILE = ROOT / "data" / "queries.txt"
DOCS = ROOT / "docs"
SITE = "https://krammer0.github.io/ai-overview-citations"
ACTOR = (
    "https://apify.com/krammer/google-ai-overview-scraper"
    "?utm_source=aio-leaderboard&utm_medium=pages"
)
MCP_CMD = (
    'claude mcp add --transport http aio '
    '"https://mcp.apify.com/?tools=krammer/google-ai-overview-scraper"'
)
TOP_N = 20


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

NAV = """\
<nav><a href="index.html">Leaderboard</a><a href="questions.html">Questions</a>\
<a href="domain.html">By domain</a></nav>"""


def page(title, description, body, canonical):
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
        f"{NAV}\n{body}\n{footer_html()}\n</main>\n</body>\n</html>\n"
    )


def footer_html():
    return (
        "<footer>\n<h2>Run it yourself</h2>\n"
        "<p>This leaderboard is built from a public Apify actor that scrapes "
        f'Google AI Overviews. Run it on your own questions: '
        f'<a href="{html.escape(ACTOR)}" rel="nofollow">'
        "krammer/google-ai-overview-scraper on Apify</a>.</p>\n"
        "<p>Or add it as an MCP tool to Claude Code:</p>\n"
        f"<code>{html.escape(MCP_CMD)}</code>\n"
        "<p>Code is MIT licensed. Data in <code>data/</code> is CC BY 4.0.</p>\n"
        "</footer>"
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


def build_index(week, weekdata):
    stats = weekdata["stats"]
    rows = weekdata["ranking"][:TOP_N]
    out = [
        f'<h1>Which sites does Google AI Overview cite for personal finance '
        f"questions?</h1>",
        f'<p class="lede">Weekly leaderboard for the week of '
        f"{html.escape(week)} (UTC). AI Overviews collected from Google "
        f"search results for a fixed set of {stats['tracked']} personal finance "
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
        "Which sites does Google AI Overview cite for personal finance "
        "questions? (weekly)",
        "Weekly ranking of the domains Google AI Overview cites for "
        f"{stats['tracked']} personal finance questions. Updated every Monday.",
        "\n".join(out),
        f"{SITE}/index.html",
    )


def build_questions(week, weekdata):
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
        "Google AI Overview sources for personal finance questions (weekly)",
        "Each personal finance question, a short AI Overview summary, and the "
        "cited sources in display order.",
        "\n".join(out),
        f"{SITE}/questions.html",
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


def build_domain(week, weekdata):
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
        "Look up a domain in Google AI Overview citations",
        "See which personal finance questions cited a given domain in Google "
        "AI Overviews, and at which positions.",
        body,
        f"{SITE}/domain.html",
    )


def build_sitemap():
    urls = ["index.html", "questions.html", "domain.html"]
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


# --------------------------------------------------------------------- main


def main():
    raw_files = sorted(RAW_DIR.glob("*.json"))
    if not raw_files:
        print(f"no raw data in {RAW_DIR}", file=sys.stderr)
        return 1
    tracked = 0
    if QUERIES_FILE.exists():
        tracked = sum(
            1
            for line in QUERIES_FILE.read_text(encoding="utf-8").splitlines()
            if line.strip()
        )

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

    if DOCS.exists():
        shutil.rmtree(DOCS)
    (DOCS / "data").mkdir(parents=True)

    (DOCS / "index.html").write_text(build_index(latest_week, latest), encoding="utf-8")
    (DOCS / "questions.html").write_text(
        build_questions(latest_week, latest), encoding="utf-8"
    )
    (DOCS / "domain.html").write_text(build_domain(latest_week, latest), encoding="utf-8")
    (DOCS / "sitemap.xml").write_text(build_sitemap(), encoding="utf-8")
    (DOCS / "robots.txt").write_text(ROBOTS, encoding="utf-8")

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
    for dom, hits in index.items():
        merged = {}
        for hit in hits:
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
        (DOCS / "data" / name).write_text(text + "\n", encoding="utf-8")

    dump("latest.json", latest_json)
    for week in sorted(weeks):
        dump(f"{week}.json", weeks[week])
    dump("history.json", history)

    print(f"built {len(weeks)} week(s); latest {latest_week}; "
          f"{latest['stats']['domains']} domains")
    return 0


if __name__ == "__main__":
    sys.exit(main())
