"""
github_logs.py — Fetch CI failure logs from GitHub Actions API
"""

import os
import io
import zipfile
import requests
from dataclasses import dataclass
from typing import Optional
from rich.console import Console

console = Console()

GITHUB_API = "https://api.github.com"


@dataclass
class WorkflowRun:
    id: int
    name: str
    status: str
    conclusion: str
    html_url: str
    created_at: str
    head_branch: str
    head_sha: str


@dataclass
class JobLog:
    job_id: int
    job_name: str
    conclusion: str
    raw_log: str
    run_id: int
    repo: str


class GitHubLogFetcher:
    def __init__(self, token: Optional[str] = None):
        self.token = token or os.environ.get("GITHUB_TOKEN")
        if not self.token:
            raise ValueError("GITHUB_TOKEN not set. Export it or pass token= to constructor.")
        self.headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    def _get(self, url: str, params: dict = None) -> dict:
        resp = requests.get(url, headers=self.headers, params=params)
        resp.raise_for_status()
        return resp.json()

    def get_failed_runs(self, repo: str, limit: int = 10) -> list[WorkflowRun]:
        """Return the last `limit` failed workflow runs for a repo."""
        url = f"{GITHUB_API}/repos/{repo}/actions/runs"
        data = self._get(url, params={"status": "failure", "per_page": limit})
        runs = []
        for r in data.get("workflow_runs", []):
            runs.append(WorkflowRun(
                id=r["id"],
                name=r["name"],
                status=r["status"],
                conclusion=r["conclusion"],
                html_url=r["html_url"],
                created_at=r["created_at"],
                head_branch=r["head_branch"],
                head_sha=r["head_sha"],
            ))
        console.log(f"[cyan]Found {len(runs)} failed runs for [bold]{repo}[/bold]")
        return runs

    def get_latest_failed_run(self, repo: str) -> Optional[WorkflowRun]:
        runs = self.get_failed_runs(repo, limit=1)
        return runs[0] if runs else None

    def get_failed_jobs(self, repo: str, run_id: int) -> list[dict]:
        """Return jobs that failed within a specific run."""
        url = f"{GITHUB_API}/repos/{repo}/actions/runs/{run_id}/jobs"
        data = self._get(url)
        failed = [j for j in data.get("jobs", []) if j.get("conclusion") == "failure"]
        console.log(f"[yellow]  {len(failed)} failed job(s) in run {run_id}")
        return failed

    def fetch_job_logs(self, repo: str, job_id: int) -> str:
        """Download raw log text for a specific job."""
        url = f"{GITHUB_API}/repos/{repo}/actions/jobs/{job_id}/logs"
        resp = requests.get(url, headers=self.headers, allow_redirects=True)
        if resp.status_code == 200:
            return resp.text
        # GitHub may redirect to a signed S3 URL
        if resp.status_code in (301, 302):
            redirect_url = resp.headers.get("Location")
            r2 = requests.get(redirect_url)
            return r2.text
        resp.raise_for_status()

    def fetch_run_logs_zip(self, repo: str, run_id: int) -> dict[str, str]:
        """
        Download the full run log zip and extract all log files.
        Returns dict of {filename: log_text}.
        """
        url = f"{GITHUB_API}/repos/{repo}/actions/runs/{run_id}/logs"
        resp = requests.get(url, headers=self.headers, allow_redirects=True)
        if resp.status_code == 302:
            resp = requests.get(resp.headers["Location"])

        logs = {}
        with zipfile.ZipFile(io.BytesIO(resp.content)) as z:
            for name in z.namelist():
                if name.endswith(".txt"):
                    logs[name] = z.read(name).decode("utf-8", errors="replace")
        console.log(f"[green]  Extracted {len(logs)} log file(s) from zip")
        return logs

    def get_job_logs_for_run(self, repo: str, run_id: int) -> list[JobLog]:
        """
        High-level: get all failed job logs for a run.
        Tries per-job API first, falls back to zip download.
        """
        failed_jobs = self.get_failed_jobs(repo, run_id)
        job_logs = []

        for job in failed_jobs:
            job_id = job["id"]
            job_name = job["name"]
            console.log(f"[blue]  Fetching log for job: [bold]{job_name}[/bold]")
            try:
                raw = self.fetch_job_logs(repo, job_id)
                job_logs.append(JobLog(
                    job_id=job_id,
                    job_name=job_name,
                    conclusion=job["conclusion"],
                    raw_log=raw,
                    run_id=run_id,
                    repo=repo,
                ))
            except Exception as e:
                console.log(f"[red]  Failed to fetch job {job_id}: {e}")

        return job_logs