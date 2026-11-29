# AI Overview Citations — personal finance leaderboard

A static site that ranks the domains Google AI Overview cites for a fixed set of
30 personal finance questions. Updated every Monday. Published on GitHub Pages at
<https://krammer0.github.io/ai-overview-citations/>.

## What this is

- **index.html** — weekly top 20 domains with rank change against the previous week.
- **questions.html** — every question, a 300-character AI Overview excerpt, and
  its cited sources in Google's display order.
- **domain.html** — client-side lookup: which questions cited a given domain, at
  which positions.

## Where the data comes from

A public Apify actor, [krammer/google-ai-overview-scraper](https://apify.com/krammer/google-ai-overview-scraper),
runs weekly as an actor task over the 30 questions in `data/queries.txt` and
stores one dataset per run. A GitHub Actions workflow runs every Monday at
14:00 UTC, downloads the last successful dataset, rebuilds `docs/`, and commits
the result.

Each dataset item looks like:

```json
{"query": "…", "type": "live", "text": "…",
 "sources": [{"url": "…", "title": "…", "description": "…"}]}
```

`sources` follow Google's display order; position = index + 1. Questions with no
AI Overview are absent from the dataset.

## Run it yourself

1. Create an actor task on Apify for
   [krammer/google-ai-overview-scraper](https://apify.com/krammer/google-ai-overview-scraper)
   and note its task ID.
2. Set two values: `APIFY_TOKEN` (repository secret) and `TASK_ID` (repository
   variable).
3. Copy `.github/workflows/weekly.yml` into your fork, or run locally:

```sh
export APIFY_TOKEN=... TASK_ID=...
python scripts/fetch.py   # writes data/raw/<YYYY-MM-DD>.json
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

## License

- Code in this repository is under the MIT License (see `LICENSE`).
- Data under `data/` is licensed under
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Cite this
  repository when you reuse it.
