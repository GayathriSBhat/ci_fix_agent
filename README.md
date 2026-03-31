# CI Fix Agent

CI Fix Agent is a small CLI that helps analyze failed GitHub Actions runs and suggest practical fixes.

It pulls failure logs from GitHub, extracts useful error signals, stores past failures in a local ChromaDB vector store, and uses Gemini to generate a root-cause analysis plus next steps.

## What it does

- Fetches the latest failed workflow run for a repository, or a specific run by ID
- Extracts error patterns from job logs
- Searches for similar historical failures in ChromaDB
- Sends the log context to Gemini for a fix suggestion
- Stores parsed failures locally so future runs have more context

## Project Layout

- `ci_fix_agent/cli.py` - Typer CLI entry point
- `ci_fix_agent/core/github_logs.py` - GitHub Actions API integration
- `ci_fix_agent/core/error_extractor.py` - Log parsing and error extraction
- `ci_fix_agent/core/vector_store.py` - Local ChromaDB storage and similarity search
- `ci_fix_agent/agent/agent.py` - Gemini-backed fix suggestion agent
- `ci_fix_agent/config.py` - Environment-based settings

## Requirements

- Python 3.11+
- A GitHub personal access token with access to the target repository
- A Gemini API key

## Installation

This project is set up for `uv`.

```bash
uv sync
```

If you prefer editable installs:

```bash
uv pip install -e .
```

## Configuration

Create a `.env` file in the project root:

```env
GITHUB_TOKEN=ghp_your_token_here
GEMINI_API_KEY=your_gemini_api_key_here
CHROMA_PERSIST_DIR=./chroma_db
```

`CHROMA_PERSIST_DIR` is optional. If omitted, the app uses `./chroma_db`.

## Usage

The CLI is exposed as `ci-fix`.

### Analyze the latest failed run

```bash
ci-fix analyze --repo owner/name
```

### Analyze a specific run

```bash
ci-fix analyze --repo owner/name --run-id 123456789
```

### Skip writing the result to ChromaDB

```bash
ci-fix analyze --repo owner/name --no-store
```

### Dry run without calling Gemini

```bash
ci-fix analyze --repo owner/name --dry-run
```

### Build a local dataset from failed runs

```bash
ci-fix build-dataset --repo owner/name --limit 10
```

This ingests failed runs into the local ChromaDB store so future queries and analyses have more context.

### Search for similar failures

```bash
ci-fix query --text "ModuleNotFoundError: No module named requests" --top 5
```

You can optionally filter by repository:

```bash
ci-fix query --text "npm ERR! missing script" --repo owner/name
```

### Check storage status

```bash
ci-fix status
```

## How It Works

1. The CLI fetches failed workflow runs and job logs from the GitHub Actions API.
2. `ErrorExtractor` cleans the logs and looks for common failure patterns such as Python exceptions, npm errors, Docker issues, timeouts, and test failures.
3. The extracted log summary is embedded and stored in ChromaDB.
4. Similar historical failures are retrieved and passed to Gemini as extra context.
5. Gemini returns a markdown response with:
   - Root cause
   - Fix
   - Prevention
   - Confidence

## Data Storage

- ChromaDB data is stored locally in `./chroma_db` by default
- This directory is safe to delete if you want to start fresh
- The repository currently includes a local ChromaDB snapshot, but you can regenerate it with `build-dataset`

## Troubleshooting

- If you see `GITHUB_TOKEN not set`, make sure the token is present in `.env` or your shell environment
- If you see `GEMINI_API_KEY not set`, add the key before running `analyze`
- If `query` says the database is empty, run `build-dataset` first
- If GitHub returns no failed runs, make sure the repository name is in `owner/name` format and that the token can access it

## Notes

- `analyze` automatically uses the latest failed workflow run when `--run-id` is not provided
- `--dry-run` is useful for testing the pipeline without making Gemini API calls
- The current implementation is optimized for GitHub Actions logs, but the parsing layer is intentionally broad so it can catch many common failure types

