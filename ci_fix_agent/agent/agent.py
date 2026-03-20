"""
agent.py — AI Agent that uses Gemini to suggest fixes for CI errors
"""

import os
import json
import google.genai as genai
from dataclasses import dataclass
from typing import Optional
from rich.console import Console
from rich.panel import Panel
from rich.markdown import Markdown

from ci_fix_agent.core.error_extractor import ParsedLog

console = Console()

GEMINI_MODEL = "gemini-2.0-flash"

FIX_PROMPT_TEMPLATE = """
You are an expert DevOps and software engineer. A GitHub Actions CI pipeline has failed.
Analyze the error log below and provide:

1. **Root Cause** — What caused this failure? Be specific.
2. **Fix** — Exact steps to fix it (code changes, config changes, commands to run).
3. **Prevention** — How to prevent this in future CI runs.
4. **Confidence** — High / Medium / Low based on how clear the error is.

Keep fixes concrete and actionable. Include code snippets where applicable.

---
REPO: {repo}
JOB: {job_name}
SUMMARY: {summary}

ERRORS DETECTED:
{errors_block}

SIMILAR PAST FAILURES (for context):
{similar_block}

RAW LOG TAIL:
```
{log_tail}
```
---

Respond in markdown format.
""".strip()


@dataclass
class FixSuggestion:
    job_name: str
    repo: str
    run_id: int
    root_cause: str
    fix_steps: str
    prevention: str
    confidence: str
    raw_response: str


class CIFixAgent:
    def __init__(self, api_key: Optional[str] = None):
        key = api_key or os.environ.get("GEMINI_API_KEY")
        if not key:
            raise ValueError("GEMINI_API_KEY not set.")
        self.client = genai.Client(api_key=key)
        console.log(f"[green]Gemini agent ready ({GEMINI_MODEL})")

    def _build_errors_block(self, parsed: ParsedLog) -> str:
        lines = []
        for i, err in enumerate(parsed.errors[:8], 1):
            lines.append(f"[{i}] ({err.category}) {err.snippet[:300]}")
            if err.context_lines:
                lines.append("  Context: " + " | ".join(err.context_lines[:3]))
        return "\n".join(lines) if lines else "No specific error patterns matched."

    def _build_similar_block(self, similar_hits: list[dict]) -> str:
        if not similar_hits:
            return "No similar past failures found."
        lines = []
        for h in similar_hits[:3]:
            m = h["metadata"]
            sim = h["similarity"]
            lines.append(
                f"• [{sim:.0%} similar] {m.get('repo', '?')} / {m.get('job_name', '?')}: "
                f"{m.get('summary', '')[:200]}"
            )
        return "\n".join(lines)

    def suggest_fix(
        self,
        parsed: ParsedLog,
        similar_hits: list[dict] = None,
    ) -> FixSuggestion:
        """Call Gemini to generate a fix suggestion for a parsed CI failure."""
        similar_hits = similar_hits or []

        prompt = FIX_PROMPT_TEMPLATE.format(
            repo=parsed.repo,
            job_name=parsed.job_name,
            summary=parsed.summary,
            errors_block=self._build_errors_block(parsed),
            similar_block=self._build_similar_block(similar_hits),
            log_tail=parsed.full_log_snippet[-2000:],
        )

        console.log(f"[blue]Sending to Gemini: job=[bold]{parsed.job_name}[/bold]")
        response = self.client.models.generate_content(model=GEMINI_MODEL, contents=prompt)
        raw = response.text

        # Parse structured sections from markdown response
        root_cause = self._extract_section(raw, "Root Cause")
        fix_steps = self._extract_section(raw, "Fix")
        prevention = self._extract_section(raw, "Prevention")
        confidence = self._extract_section(raw, "Confidence", single_line=True)

        return FixSuggestion(
            job_name=parsed.job_name,
            repo=parsed.repo,
            run_id=parsed.run_id,
            root_cause=root_cause,
            fix_steps=fix_steps,
            prevention=prevention,
            confidence=confidence,
            raw_response=raw,
        )

    def _extract_section(self, text: str, heading: str, single_line: bool = False) -> str:
        """Extract a markdown section by heading name."""
        import re
        pattern = rf"##?\s*\d*\.?\s*\*?\*?{re.escape(heading)}\*?\*?\s*[—\-]?\s*\n(.*?)(?=\n##|\Z)"
        match = re.search(pattern, text, re.IGNORECASE | re.DOTALL)
        if not match:
            return "See full response."
        content = match.group(1).strip()
        if single_line:
            return content.split("\n")[0].strip()
        return content

    def print_suggestion(self, fix: FixSuggestion):
        """Pretty-print a fix suggestion to the terminal."""
        console.print()
        console.print(Panel(
            f"[bold cyan]{fix.repo}[/bold cyan] / [yellow]{fix.job_name}[/yellow]  "
            f"  Run #{fix.run_id}",
            title="🔴 CI Failure Analysis",
            border_style="red",
        ))
        console.print(Markdown(fix.raw_response))
        console.print()

    def suggest_fix(self, parsed: ParsedLog, similar_hits: list[dict] = None, dry_run: bool = False) -> FixSuggestion:

        if dry_run:                  
            return FixSuggestion(
                job_name=parsed.job_name,
                repo=parsed.repo,
                run_id=parsed.run_id,
                root_cause="[DRY RUN] This is a dummy root cause.",
                fix_steps="[DRY RUN] This is a dummy fix step.",
                prevention="[DRY RUN] This is a dummy prevention tip.",
                confidence="High",
                raw_response="[DRY RUN] No Gemini API call was made.",
            )
        