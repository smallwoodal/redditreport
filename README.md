# redditreport

`redditreport` is a local-first Streamlit app that analyzes a public Reddit thread URL or subreddit feed URL and generates a trust-oriented report with:

- coverage and integrity metrics (non-LLM)
- deterministic spot checks (non-LLM)
- evidence-first themes (LLM optional)
- sentiment over time with bucket sizes
- upvote-weighted vs unweighted sentiment view
- manual check lane (top 10 comments)

The app works without Reddit API auth and without any LLM key. If no LLM key is configured, it still produces integrity panels and raw exports, and clearly marks AI sections as disabled.

## Core Behavior

- Fetches thread/comments via public Reddit JSON endpoint (`<thread_url>.json`)
- If a subreddit feed URL is provided, automatically discovers all thread posts in the feed listing and aggregates comments across all discovered threads
- Caches HTTP responses in local SQLite
- Uses rate limiting between requests
- Flattens comment tree with normalized schema:
  - `id, author, created_utc, score, body, depth, parent_id, permalink, is_deleted, is_removed`
- Detects likely truncation and retrieval limits
- Exports report and raw data per run under `outputs/<timestamp>/`

## Trust and Anti-Hallucination

### 1) Coverage panel (non-LLM)
Always includes:

- `fetched_comment_count`
- `expected_comment_count` (when available)
- `deleted_or_removed_count` and `%`
- oldest/newest timestamps
- truncation flag + reasons

### 2) Spot checks panel (non-LLM)
Always includes:

- 2 random comments
- 1 top-voted comment
- 1 newest comment

Each row contains permalink, snippet, and timestamp.

### 3) Evidence-first LLM workflow

- Step A: model must return structured themes with supporting `comment_id`/`permalink` references only
- Step B: narrative summary is generated from Step A evidence payload
- Evidence guard: each theme must have at least 2 valid evidence comments or is labeled `UNSUPPORTED`

## Sentiment

- Heuristic lexicon sentiment (always available)
- Auto time bucket granularity:
  - hour for short ranges
  - day for medium ranges
  - week for long ranges
- Each bucket includes size (`count`)
- Weighted and unweighted averages are both computed
- UI toggle allows upvote-weighted vs unweighted when upvotes are available

## LLM Provider Autodetect

Implemented in `core/llm/client.py` via `get_client_from_env()`.

Order:

1. If `LLM_PROVIDER` is set (`anthropic` or `openai`), use that provider.
2. If not set:
   - use Anthropic if `ANTHROPIC_API_KEY` is set
   - else use OpenAI if `OPENAI_API_KEY` is set
   - else no LLM mode

Defaults:

- Anthropic model: `claude-opus-4-5-20251101`
- OpenAI model: `gpt-4.1-mini`

Notes:

- The app loads environment variables from both project `.env` and global `~/.env` (without overriding already-set values).
- If an Anthropic model is deprecated or not found, the client auto-discovers available models via Anthropic's `/v1/models` endpoint and retries with a compatible model (Opus-first preference).

## Outputs

Each run writes to `outputs/<timestamp>/`:

- `report.html`
- `report.md`
- `comments.jsonl`
- `analysis.json`

Streamlit provides download buttons for HTML and Markdown reports.

## Local Run (Python)

### Prereqs

- Python 3.11+

### Steps

```bash
cd redditreport
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
streamlit run app.py
```

Open: `http://localhost:8501`

## Docker Run (Recommended)

```bash
cd redditreport
cp .env.example .env
docker compose up --build
```

Open: `http://localhost:8501`

## Demo Steps

1. Start the app.
2. Paste a Reddit thread URL.
3. Click **Generate report**.
4. Review integrity + spot checks + sentiment + themes.
5. Download `report.md` and `report.html`.
6. Inspect raw artifacts in `outputs/<timestamp>/`.

## Public Release Checklist

Before pushing this repo to a public remote:

1. Ensure real secrets are only in your local/global `.env`, never in repo files.
2. Remove local artifacts:
   - `.env`, `.venv/`, `.cache/`, `.pytest_cache/`, `__pycache__/`, `.streamlit.log`, `.superdesign/`
3. Clear generated run data:
   - keep only `outputs/.gitkeep` under `outputs/`
4. Run the built-in audit script:

```bash
bash scripts/public_release_check.sh
```

If the script reports `Public release check PASSED.`, the workspace is in a safe baseline state for publishing.

## Security Notes

- URL fetching is restricted to Reddit domains (`reddit.com` and subdomains) to avoid arbitrary host fetches.
- Generated `report.html` content is sanitized through an allowlist before writing to disk.
- LLM/API keys are read from local/global env files only and are never exported in report artifacts.

## Limitations

- Uses unauthenticated public Reddit JSON only.
- Some threads may be truncated due to `more` placeholders or endpoint limits.
- Deleted/removed comments cannot be recovered.
- LLM output quality depends on provider/model and available context.
- Sentiment is heuristic (lexicon-based), not a full contextual sentiment model.
