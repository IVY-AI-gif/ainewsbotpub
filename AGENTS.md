# AGENTS.md

## Cursor Cloud specific instructions

### Project overview

AI News Bot — a Python CLI pipeline that fetches tweets from a Twitter List via RapidAPI, processes them through MiniMax M2.5 LLM, and writes structured Xiaohongshu-style content outlines to a Notion database. See `README.md` for full details.

### Running the application

```bash
NO_PROXY="*" python main.py
```

The `NO_PROXY="*"` prefix bypasses local proxy settings. The pipeline has 3 sequential steps: fetch tweets → AI rewrite → write to Notion.

### Required environment variables

All 5 must be set (via `.env` file or shell environment):
- `RAPIDAPI_KEY` — RapidAPI Twitter proxy key
- `TWITTER_LIST_ID` — Twitter List ID to fetch from
- `MINIMAX_API_KEY` — MiniMax LLM API key (also used for optional image generation)
- `NOTION_API_KEY` — Notion integration token
- `NOTION_DATABASE_ID` — Target Notion database ID

The code reads these via `os.getenv()` after `load_dotenv()`, so pre-existing shell env vars work without a `.env` file.

### Known caveats

- **MiniMax rate limits**: The MiniMax M2.5 API has strict per-account usage quotas. A 429 error with "usage limit exceeded" means the account's quota is exhausted — this is not a code bug. Wait or use a different API key.
- **No tests**: The repository has no automated test suite (no `tests/` directory, no pytest/unittest config). Validation is done by running `python main.py` end-to-end.
- **No linter config**: No `.flake8`, `pyproject.toml[tool.ruff]`, or similar linting configuration exists. Use `python -m py_compile <file>` for basic syntax checks.
- **No build step**: This is a pure Python script — no compilation or build required.
- **Dependencies install to user site**: `pip install -r requirements.txt` installs to `~/.local/lib/python3.12/` since system site-packages is not writable. This works fine for development.
