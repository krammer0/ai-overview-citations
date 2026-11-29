# AI Overview Citations — weekly leaderboards by topic

A static site that ranks the domains Google AI Overview cites, separately for
each topic. Topics today: **personal finance** and **B2B SaaS**, 30 fixed
questions each. Updated every Monday. Published on GitHub Pages at
<https://krammer0.github.io/ai-overview-citations/>.

## What this is

- **index.html** — hub. One section per topic: week, stats, top 10 domains, and
  a link to the full leaderboard. When two or more topics have data, a
  "Cited across topics" table lists domains ranked in the top 20 of every topic.
- **&lt;topic&gt;/index.html** — weekly top 20 domains for that topic, with rank
  change against that topic's previous week.
- **&lt;topic&gt;/questions.html** — every question, a 300-character AI Overview
  excerpt, and its cited sources in Google's display order.
- **&lt;topic&gt;/domain.html** — client-side lookup: which questions cited a
  given domain, at which positions.
- **questions.html**, **domain.html** at the site root — redirects to the
  `finance` pages, kept so old links keep working.

## Topics

The topic list is data, not code: `data/verticals.json`.

```json
[
  {"slug": "finance", "label": "personal finance", "env": "TASK_ID_FINANCE"},
  {"slug": "saas", "label": "B2B SaaS", "env": "TASK_ID_SAAS"}
]
```

Array order is the order the hub lists topics in. Each entry names:

- `slug` — path segment and `utm_campaign` value.
- `label` — the visible name on the pages.
- `env` — the environment variable that holds this topic's Apify task ID.

## Directory layout

```text
data/verticals.json                 topic list
data/<slug>/queries.txt             the tracked questions for that topic
data/<slug>/raw/<YYYY-MM-DD>.json   one dataset per weekly run
docs/index.html                     hub
docs/<slug>/index.html              per-topic leaderboard
docs/<slug>/questions.html          per-topic question list
docs/<slug>/domain.html             per-topic domain lookup
docs/<slug>/data/*.json             latest, per-week, and history data
docs/questions.html                 redirect to finance/questions.html
docs/domain.html                    redirect to finance/domain.html
docs/sitemap.xml, docs/robots.txt
```

## Where the data comes from

A public Apify actor, [krammer/google-ai-overview-scraper](https://apify.com/krammer/google-ai-overview-scraper),
runs weekly as one actor task per topic over that topic's `queries.txt`. A
GitHub Actions workflow runs every Monday at 14:00 UTC, downloads the last
successful dataset of each task, rebuilds `docs/`, and commits the result. A
topic that fails does not block the others; the job is still marked failed at
the end so the problem is visible.

Each dataset item looks like:

```json
{"query": "…", "type": "live", "text": "…",
 "sources": [{"url": "…", "title": "…", "description": "…"}]}
```

`sources` follow Google's display order; position = index + 1. Questions with no
AI Overview are absent from the dataset.

## Run it yourself

1. Create one actor task per topic on Apify for
   [krammer/google-ai-overview-scraper](https://apify.com/krammer/google-ai-overview-scraper)
   and note each task ID.
2. Set these repository values:
   - `APIFY_TOKEN` — repository secret, shared by all topics.
   - `TASK_ID_FINANCE`, `TASK_ID_SAAS` — repository variables, one per topic
     (`TASK_ID_<SLUG>` uppercased).
3. Copy `.github/workflows/weekly.yml` into your fork, or run locally:

```sh
export APIFY_TOKEN=...
export TASK_ID_FINANCE=... TASK_ID_SAAS=...
python scripts/fetch.py   # writes data/<slug>/raw/<YYYY-MM-DD>.json
python scripts/build.py   # rebuilds docs/
```

Use it as an MCP tool inside Claude Code:

```sh
claude mcp add --transport http aio "https://mcp.apify.com/?tools=krammer/google-ai-overview-scraper"
```

Requirements: Python 3.12+, standard library only. Tests use pytest.

```sh
python -m pytest -q tests
```

## Add a topic

No code changes needed:

1. Add an entry to `data/verticals.json`.
2. Create `data/<slug>/queries.txt` with the tracked questions.
3. Create the Apify actor task, and add the `TASK_ID_<SLUG>` repository
   variable (uppercase slug).
4. Wait for the next weekly run, or run `scripts/fetch.py` by hand.

## License

- Code in this repository is under the MIT License (see `LICENSE`).
- Data under `data/` is licensed under
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Cite this
  repository when you reuse it.
