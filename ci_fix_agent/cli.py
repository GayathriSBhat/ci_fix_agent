"""
ci_fix_agent/cli.py — Typer CLI entry point.

Commands
--------
  analyze       Fetch latest (or specific) failed run and suggest a fix
  build-dataset Ingest past failed runs into ChromaDB
  query         Search ChromaDB for similar past errors
  status        Show ChromaDB collection stats
"""

from __future__ import annotations

import typer
from typing import Optional
from rich.console import Console
from rich.table import Table

from ci_fix_agent.config import get_settings
from ci_fix_agent.core.github_logs import GitHubLogFetcher
from ci_fix_agent.core.error_extractor import ErrorExtractor
from ci_fix_agent.core.vector_store import CIVectorStore
from ci_fix_agent.agent.agent import CIFixAgent

app = typer.Typer(
    name="ci-fix",
    help="🤖 AI-powered GitHub Actions failure analyzer",
    add_completion=False,
)
console = Console()


def _get_components():
    cfg = get_settings()
    return (
        GitHubLogFetcher(token=cfg.github_token),
        ErrorExtractor(),
        CIVectorStore(persist_dir=cfg.chroma_persist_dir),
        CIFixAgent(api_key=cfg.gemini_api_key),
    )


# ── analyze ──────────────────────────────────────────────────────────────────

@app.command()
def analyze(
    repo: str = typer.Option(..., "--repo", "-r", help="GitHub repo — owner/name"),
    run_id: Optional[int] = typer.Option(None, "--run-id", help="Specific workflow run ID"),
    no_store: bool = typer.Option(False, "--no-store", help="Skip saving result to ChromaDB"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Skip Gemini API, return dummy fix"),
):
    """Analyze a CI failure and get an AI-generated fix suggestion."""
    fetcher, extractor, store, agent = _get_components()

    # 1. Resolve run ID
    if run_id:
        console.log(f"[cyan]Using run ID {run_id}")
    else:
        run = fetcher.get_latest_failed_run(repo)
        if not run:
            console.print(f"[red]No failed runs found for [bold]{repo}[/bold]")
            raise typer.Exit(1)
        run_id = run.id
        console.log(
            f"[cyan]Latest failed run: [bold]{run.name}[/bold] "
            f"(#{run_id})  branch=[bold]{run.head_branch}[/bold]  {run.created_at}"
        )

    # 2. Fetch failed job logs
    job_logs = fetcher.get_job_logs_for_run(repo, run_id)
    if not job_logs:
        console.print("[red]No failed job logs found.")
        raise typer.Exit(1)

    for job_log in job_logs:
        console.rule(f"[bold yellow]{job_log.job_name}")

        # 3. Extract errors
        parsed = extractor.extract(
            job_name=job_log.job_name,
            raw_log=job_log.raw_log,
            run_id=run_id,
            repo=repo,
        )
        _print_errors(parsed)

        # 4. Embed text
        embed_text = extractor.format_for_embedding(parsed)

        # 5. Query similar past failures
        similar = store.query(embed_text, n_results=3)

        # 6. Store (unless skipped)
        if not no_store:
            store.upsert(parsed, embed_text, extractor)

        # 7. Gemini fix
        fix = agent.suggest_fix(parsed, similar_hits=similar, dry_run=dry_run)
        agent.print_suggestion(fix)


# ── build-dataset ─────────────────────────────────────────────────────────────

@app.command()
def build_dataset(
    repo: str = typer.Option(..., "--repo", "-r", help="GitHub repo — owner/name"),
    limit: int = typer.Option(10, "--limit", "-n", help="Number of failed runs to ingest"),
):
    """Ingest past CI failures into ChromaDB to improve future suggestions."""
    fetcher, extractor, store, _ = _get_components()

    runs = fetcher.get_failed_runs(repo, limit=limit)
    if not runs:
        console.print(f"[yellow]No failed runs found for {repo}")
        raise typer.Exit()

    total = 0
    for run in runs:
        console.rule(f"[dim]Run {run.id} — {run.name}")
        for job_log in fetcher.get_job_logs_for_run(repo, run.id):
            parsed = extractor.extract(
                job_name=job_log.job_name,
                raw_log=job_log.raw_log,
                run_id=run.id,
                repo=repo,
            )
            embed_text = extractor.format_for_embedding(parsed)
            store.upsert(parsed, embed_text, extractor)
            total += 1

    console.print(f"\n[bold green]✓ Dataset built — {total} job log(s) stored in ChromaDB")


# ── query ─────────────────────────────────────────────────────────────────────

@app.command()
def query(
    text: str = typer.Option(..., "--text", "-t", help="Error text to search for"),
    repo: Optional[str] = typer.Option(None, "--repo", "-r", help="Filter by repo (optional)"),
    top: int = typer.Option(5, "--top", "-n", help="Number of results to return"),
):
    """Search ChromaDB for similar past CI failures."""
    _, _, store, _ = _get_components()

    if store.count() == 0:
        console.print("[yellow]ChromaDB is empty — run [bold]build-dataset[/bold] first.")
        raise typer.Exit()

    hits = store.query(text, n_results=top, repo_filter=repo)

    table = Table(title="Similar Past Failures", border_style="cyan")
    table.add_column("Similarity", style="green", width=12)
    table.add_column("Repo", style="cyan")
    table.add_column("Job")
    table.add_column("Run ID", width=12)
    table.add_column("Summary")

    for h in hits:
        m = h["metadata"]
        table.add_row(
            f"{h['similarity']:.0%}",
            m.get("repo", ""),
            m.get("job_name", ""),
            m.get("run_id", ""),
            m.get("summary", "")[:100],
        )

    console.print(table)


# ── status ────────────────────────────────────────────────────────────────────

@app.command()
def status():
    """Show ChromaDB collection stats."""
    _, _, store, _ = _get_components()
    console.print(f"[bold]ChromaDB documents stored:[/bold] {store.count()}")






# ── helpers ───────────────────────────────────────────────────────────────────

def _print_errors(parsed):
    if not parsed.errors:
        console.print("[yellow]  No error patterns matched.")
        return
    table = Table(title="Extracted Errors", border_style="yellow", show_lines=True)
    table.add_column("Category", style="yellow", width=16)
    table.add_column("Snippet")
    for e in parsed.errors[:10]:
        table.add_row(e.category, e.snippet[:120].replace("\n", " "))
    console.print(table)