#!/usr/bin/env python3
"""Synchronize the curated project table in the profile README."""

import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
USERNAME = "laiqa94"
API_ROOT = "https://api.github.com"
API_VERSION = "2022-11-28"
PROJECTS_PATH = ROOT / ".github" / "featured-projects.json"
README_PATH = ROOT / "README.md"
START_MARKER = "<!-- AUTO:PROJECTS:START -->"
END_MARKER = "<!-- AUTO:PROJECTS:END -->"
USER_AGENT = "laiqa94-profile-readme"
ACTIVE_WINDOW = timedelta(days=180)


def request_json(url, token):
    request = Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": API_VERSION,
            "User-Agent": USER_AGENT,
        },
    )
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def markdown_cell(value):
    value = re.sub(r"\s+", " ", str(value))
    return value.replace("\\", "\\\\").replace("|", "\\|").strip()


def replace_projects_section(readme, content):
    pattern = re.compile(
        re.escape(START_MARKER) + r".*?" + re.escape(END_MARKER), re.DOTALL
    )
    replacement = f"{START_MARKER}\n{content}\n{END_MARKER}"
    updated, count = pattern.subn(lambda _: replacement, readme)
    if count != 1:
        raise ValueError(
            f"Expected exactly one managed projects section, found {count}"
        )
    return updated


def validate_demo_url(url):
    """Return a healthy HTTPS demo URL, omit gone demos, and surface probe errors."""
    if not url:
        return None

    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or re.search(r"[\s<>\\]", url)
    ):
        raise ValueError(f"Demo URL must be a safe HTTPS URL: {url!r}")

    request = Request(
        url,
        headers={"User-Agent": USER_AGENT},
        method="HEAD",
    )
    try:
        with urlopen(request, timeout=15) as response:
            status = response.status
            final_url = response.geturl()
    except HTTPError as error:
        if error.code in (404, 410):
            return None
        if error.code in (405, 501):
            request = Request(
                url,
                headers={"Range": "bytes=0-0", "User-Agent": USER_AGENT},
            )
            try:
                with urlopen(request, timeout=15) as response:
                    status = response.status
                    final_url = response.geturl()
            except HTTPError as fallback_error:
                if fallback_error.code in (404, 410):
                    return None
                raise
        else:
            raise

    if status in (404, 410):
        return None
    if status < 200 or status >= 400:
        raise ValueError(f"Demo URL returned HTTP {status}: {url}")

    final = urlsplit(final_url)
    if final.scheme != "https" or not final.hostname:
        return None
    return final_url


def project_status(repository, today):
    if repository["archived"]:
        return "Archived"
    pushed_at = datetime.fromisoformat(
        repository["pushed_at"].replace("Z", "+00:00")
    )
    if pushed_at.date() >= today - ACTIVE_WINDOW:
        return "Active"
    return "Quiet"


def render_projects(projects, repositories, today):
    rows = [
        "| Project | Architecture | Live demo | Repository | Status | Activity |",
        "|:--|:--|:--|:--|:--|:--|",
    ]
    for project in projects:
        name = markdown_cell(repositories[project["repo"]]["name"])
        summary = markdown_cell(project["architecture"])
        repository = repositories[project["repo"]]
        repo_url = f"https://github.com/{USERNAME}/{quote(repository['name'])}"
        demo_url = validate_demo_url((repository.get("homepage") or "").strip())
        demo = f"[open]({demo_url.replace(')', '%29')})" if demo_url else "—"
        pushed_at = datetime.fromisoformat(
            repository["pushed_at"].replace("Z", "+00:00")
        )
        rows.append(
            f"| {name} | {summary} | {demo} | [repo]({repo_url}) | "
            f"{project_status(repository, today)} | {pushed_at:%Y-%m-%d} |"
        )
    return "\n".join(rows)


def update_readme(token, now=None):
    with PROJECTS_PATH.open(encoding="utf-8") as project_file:
        projects = json.load(project_file)
    if not isinstance(projects, list) or len(projects) != 3:
        raise ValueError(f"{PROJECTS_PATH} must contain exactly three projects")

    names = [project.get("repo", "") for project in projects]
    if any(not re.fullmatch(r"[A-Za-z0-9_.-]+", name) for name in names):
        raise ValueError("Featured repository names must be valid GitHub repo names")
    if len({name.casefold() for name in names}) != len(names):
        raise ValueError("Featured repository names must be unique")
    if any(not project.get("architecture") for project in projects):
        raise ValueError("Every featured project needs an architecture summary")

    repositories = {}
    for name in names:
        repository = request_json(f"{API_ROOT}/repos/{USERNAME}/{name}", token)
        if repository.get("private") or repository.get("owner", {}).get(
            "login", ""
        ).casefold() != USERNAME.casefold():
            raise ValueError(f"Expected a public repository owned by {USERNAME}: {name}")
        if not repository.get("pushed_at"):
            raise ValueError(f"Repository has no pushed_at timestamp: {name}")
        repositories[name] = repository

    readme = README_PATH.read_text(encoding="utf-8")
    updated = replace_projects_section(
        readme,
        render_projects(
            projects,
            repositories,
            (now or datetime.now(timezone.utc)).date(),
        ),
    )
    if updated != readme:
        README_PATH.write_text(updated, encoding="utf-8")


def main():
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        raise ValueError("GITHUB_TOKEN is required to refresh profile project activity")
    update_readme(token)


if __name__ == "__main__":
    main()
