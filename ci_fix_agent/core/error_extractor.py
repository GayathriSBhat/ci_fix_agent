"""
error_extractor.py — Extract meaningful error signals from raw CI logs
"""

import re
from dataclasses import dataclass, field
from typing import Optional

# ──────────────────────────────────────────────
# Error pattern registry
# Each entry: (label, compiled_regex)
# ──────────────────────────────────────────────
ERROR_PATTERNS = [
    # Generic
    ("error",        re.compile(r"(?i)(?<!PASSED\s)error[:\s].{0,200}(?!\s*PASSED|\s*SKIPPED)", re.MULTILINE)),
    ("fatal",        re.compile(r"(?i)(fatal[:\s].{0,200})", re.MULTILINE)),
    ("exception",    re.compile(r"(?i)(?<!PASSED\s)exception[:\s].{0,200}(?!\s*PASSED|\s*SKIPPED)", re.MULTILINE)),
    ("traceback",    re.compile(r"(Traceback \(most recent call last\)[\s\S]{0,1500}?(?:\w+Error|\w+Exception).{0,200})")),

    # Node / npm
    ("npm_err",      re.compile(r"(npm ERR!.{0,200})", re.MULTILINE)),
    ("node_error",   re.compile(r"(?i)(Cannot find module.{0,200})", re.MULTILINE)),

    # Python
    ("python_error", re.compile(r"(?i)(ModuleNotFoundError|ImportError|SyntaxError|TypeError|ValueError|AttributeError).{0,300}", re.MULTILINE)),

    # Docker
    ("docker_error", re.compile(r"(?i)(docker.{0,20}(failed|error|denied).{0,200})", re.MULTILINE)),

    # Test failures
    ("test_fail",    re.compile(r"(?i)(FAILED|FAIL|AssertionError|test.*failed).{0,200}", re.MULTILINE)),

    # Exit codes
    ("exit_code",    re.compile(r"(Process completed with exit code [^0]\d*|exited with code [^0]\d*)", re.MULTILINE)),

    # OOM / resource
    ("oom",          re.compile(r"(?i)(out of memory|OOMKilled|killed|memory limit)", re.MULTILINE)),

    # Timeout
    ("timeout",      re.compile(r"(?i)(timed? ?out|deadline exceeded|job cancelled)", re.MULTILINE)),

    # Build tools
    ("make_error",   re.compile(r"(make\[?\d?\]?:.*Error \d+)", re.MULTILINE)),
    ("gradle_error", re.compile(r"(?i)(FAILURE: Build failed.{0,300})", re.MULTILINE)),
    ("maven_error",  re.compile(r"(?i)(BUILD FAILURE.{0,300})", re.MULTILINE)),

    # Lint / type check
    ("lint_error",   re.compile(r"(?i)(eslint|flake8|mypy|pylint).{0,10}(error|warning).{0,200}", re.MULTILINE)),
]

# Lines that are noise — strip before analysis
NOISE_PATTERNS = [
    re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d+Z\s*"),  # timestamps
    re.compile(r"^\s*##\[.*?\]\s*"),                                    # GitHub Actions group markers
    re.compile(r"^\s*$"),                                               # blank lines
]


@dataclass
class ExtractedError:
    category: str
    snippet: str
    line_number: Optional[int] = None
    context_lines: list[str] = field(default_factory=list)


@dataclass
class ParsedLog:
    job_name: str
    run_id: int
    repo: str
    errors: list[ExtractedError]
    summary: str          # short human-readable summary
    full_log_snippet: str  # trimmed log for embedding


class ErrorExtractor:
    def __init__(self, context_window: int = 5, max_snippet_chars: int = 4000):
        self.context_window = context_window
        self.max_snippet_chars = max_snippet_chars

    def _clean_line(self, line: str) -> str:
        for p in NOISE_PATTERNS:
            line = p.sub("", line)
        return line.rstrip()

    def _clean_log(self, raw: str) -> tuple[list[str], str]:
        """Return (cleaned_lines, joined_clean_text)."""
        lines = [self._clean_line(l) for l in raw.splitlines()]
        lines = [l for l in lines if l]  # drop empty
        return lines, "\n".join(lines)

    def extract(self, job_name: str, raw_log: str, run_id: int, repo: str) -> ParsedLog:
        lines, clean_text = self._clean_log(raw_log)
        errors: list[ExtractedError] = []
        seen_snippets: set[str] = set()

        for category, pattern in ERROR_PATTERNS:
            for match in pattern.finditer(clean_text):
                snippet = match.group(0).strip()[:400]
                key = snippet[:80]  # dedup key
                if key in seen_snippets:
                    continue
                seen_snippets.add(key)

                # Find line number and surrounding context
                char_pos = match.start()
                line_num = clean_text[:char_pos].count("\n")
                ctx_start = max(0, line_num - self.context_window)
                ctx_end = min(len(lines), line_num + self.context_window)
                context = lines[ctx_start:ctx_end]

                errors.append(ExtractedError(
                    category=category,
                    snippet=snippet,
                    line_number=line_num,
                    context_lines=context,
                ))

        summary = self._build_summary(job_name, errors)
        full_snippet = clean_text[-self.max_snippet_chars:]  # tail of log (most relevant)

        return ParsedLog(
            job_name=job_name,
            run_id=run_id,
            repo=repo,
            errors=errors,
            summary=summary,
            full_log_snippet=full_snippet,
        )

    def _build_summary(self, job_name: str, errors: list[ExtractedError]) -> str:
        if not errors:
            return f"Job '{job_name}' failed — no specific error pattern matched."
        cats = list(dict.fromkeys(e.category for e in errors))  # ordered unique
        top = errors[0].snippet[:200].replace("\n", " ")
        return f"Job '{job_name}' failed with {len(errors)} error(s). Categories: {', '.join(cats)}. Top error: {top}"

    def format_for_embedding(self, parsed: ParsedLog) -> str:
        """Build a clean text blob suitable for embedding into ChromaDB."""
        parts = [
            f"Repo: {parsed.repo}",
            f"Job: {parsed.job_name}",
            f"Summary: {parsed.summary}",
            "",
        ]
        for i, err in enumerate(parsed.errors[:10], 1):  # cap at 10 errors
            parts.append(f"[Error {i} — {err.category}]")
            parts.append(err.snippet)
            if err.context_lines:
                parts.append("Context:")
                parts.extend(f"  {l}" for l in err.context_lines[:5])
            parts.append("")
        return "\n".join(parts)[:3000]