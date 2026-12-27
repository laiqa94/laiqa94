#!/usr/bin/env python3
"""Synchronize the curated project table in the profile README."""

import html
import json
import os
import re
import sys
from collections import Counter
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
START_MARKER = "<!-- AUTO:START -->"
END_MARKER = "<!-- AUTO:END -->"
TECH_START_MARKER = "<!-- TECH:START -->"
TECH_END_MARKER = "<!-- TECH:END -->"
STATS_START_MARKER = "<!-- STATS:START -->"
STATS_END_MARKER = "<!-- STATS:END -->"
ACTIVITY_START_MARKER = "<!-- ACTIVITY:START -->"
ACTIVITY_END_MARKER = "<!-- ACTIVITY:END -->"
USER_AGENT = "laiqa94-profile-readme"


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


def replace_managed_section(readme, content, start_marker, end_marker):
    pattern = re.compile(
        re.escape(start_marker) + r".*?" + re.escape(end_marker), re.DOTALL
    )
    replacement = f"{start_marker}\n{content}\n{end_marker}"
    updated, count = pattern.subn(lambda _: replacement, readme)
    if count != 1:
        raise ValueError(
            f"Expected exactly one managed section ({start_marker}), found {count}"
        )
    return updated


def replace_projects_section(readme, content):
    return replace_managed_section(readme, content, START_MARKER, END_MARKER)


def get_public_repositories(token):
    repositories = []
    for page in range(1, 11):
        batch = request_json(
            f"{API_ROOT}/users/{USERNAME}/repos"
            f"?type=owner&sort=pushed&per_page=100&page={page}",
            token,
        )
        repositories.extend(
            repository
            for repository in batch
            if not repository["fork"]
            and not repository["archived"]
            and repository["name"].casefold() != USERNAME.casefold()
        )
        if len(batch) < 100:
            break
    return repositories


def weekly_activity(events, now=None):
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=7)
    counts = Counter()
    for event in events:
        created_at = datetime.fromisoformat(
            event["created_at"].replace("Z", "+00:00")
        )
        if created_at < cutoff:
            continue
        event_type = event["type"]
        if event_type == "PushEvent":
            counts["commits"] += event.get("payload", {}).get("size", 0)
        elif event_type == "PullRequestEvent":
            counts["pull requests"] += 1
        elif event_type == "IssuesEvent":
            counts["issues"] += 1
        elif event_type == "IssueCommentEvent":
            counts["issue / PR comments"] += 1
    return counts


def get_weekly_activity(token):
    events_in_week = []
    cutoff = datetime.now(timezone.utc) - timedelta(days=7)
    for page in range(1, 11):
        events = request_json(
            f"{API_ROOT}/users/{USERNAME}/events?per_page=100&page={page}",
            token,
        )
        if not events:
            break
        events_in_week.extend(events)
        oldest_event = datetime.fromisoformat(
            events[-1]["created_at"].replace("Z", "+00:00")
        )
        if oldest_event < cutoff or len(events) < 100:
            break
    return weekly_activity(events_in_week)


def render_tech_badges(repositories):
    languages = Counter(
        repo["language"] for repo in repositories if repo.get("language")
    )
    if not languages:
        return "<code>No language data yet.</code>"
    return " ".join(
        f"<code>{html.escape(language)}</code>"
        for language, _ in languages.most_common(8)
    )


def render_stats(repositories):
    stars = sum(repo["stargazers_count"] for repo in repositories)
    forks = sum(repo["forks_count"] for repo in repositories)
    return "\n".join(
        [
            "| Public projects | Stars | Forks |",
            "|--:|--:|--:|",
            f"| {len(repositories)} | {stars} | {forks} |",
        ]
    )


def render_activity(activity):
    rows = [
        "| Last 7 days (public GitHub events) | Count |",
        "|:--|--:|",
    ]
    rows.extend(
        f"| {label} | {activity[key]} |"
        for key, label in (
            ("commits", "Commits"),
            ("pull requests", "Pull requests"),
            ("issues", "Issues"),
            ("issue / PR comments", "Issue / PR comments"),
        )
    )
    return "\n".join(rows)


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


def render_projects(projects, repositories):
    rows = [
        "| Project | Architecture | Live demo | Repository |",
        "|:--|:--|:--|:--|",
    ]
    for project in projects:
        name = markdown_cell(repositories[project["repo"]]["name"])
        summary = markdown_cell(project["architecture"])
        repository = repositories[project["repo"]]
        repo_url = f"https://github.com/{USERNAME}/{quote(repository['name'])}"
        demo_url = validate_demo_url((repository.get("homepage") or "").strip())
        demo = f"[open]({demo_url.replace(')', '%29')})" if demo_url else "—"
        rows.append(f"| {name} | {summary} | {demo} | [repo]({repo_url}) |")
    return "\n".join(rows)


def verify_readme_media(readme):
    sources = re.findall(r"!\[[^\]]*\]\(([^)\s]+)(?:\s+[^)]*)?\)", readme)
    sources.extend(
        re.findall(r"<img\b[^>]*\bsrc=[\"']([^\"']+)[\"']", readme, re.IGNORECASE)
    )
    for source in sources:
        parsed = urlsplit(source)
        if parsed.scheme or parsed.netloc:
            if parsed.scheme != "https" or not parsed.hostname:
                raise ValueError(f"Image and badge URLs must use HTTPS: {source!r}")
            request = Request(source, headers={"User-Agent": USER_AGENT}, method="HEAD")
            try:
                with urlopen(request, timeout=15) as response:
                    status = response.status
                    final_url = response.geturl()
            except HTTPError as error:
                if error.code not in (405, 501):
                    raise ValueError(
                        f"Image or badge URL returned HTTP {error.code}: {source}"
                    ) from error
                request = Request(
                    source,
                    headers={"Range": "bytes=0-0", "User-Agent": USER_AGENT},
                )
                with urlopen(request, timeout=15) as response:
                    status = response.status
                    final_url = response.geturl()
            if status < 200 or status >= 400:
                raise ValueError(f"Image or badge URL returned HTTP {status}: {source}")
            final = urlsplit(final_url)
            if final.scheme != "https" or not final.hostname:
                raise ValueError(f"Image or badge redirected outside HTTPS: {source}")
            continue

        target = (ROOT / parsed.path).resolve()
        if not target.is_relative_to(ROOT) or not target.is_file():
            raise ValueError(f"Local image or badge does not exist: {source}")


def update_readme(token):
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

    all_repositories = get_public_repositories(token)
    activity = get_weekly_activity(token)
    readme = README_PATH.read_text(encoding="utf-8")
    updated = replace_projects_section(
        readme,
        render_projects(projects, repositories),
    )
    updated = replace_managed_section(
        updated,
        render_tech_badges(all_repositories),
        TECH_START_MARKER,
        TECH_END_MARKER,
    )
    updated = replace_managed_section(
        updated,
        render_stats(all_repositories),
        STATS_START_MARKER,
        STATS_END_MARKER,
    )
    updated = replace_managed_section(
        updated,
        render_activity(activity),
        ACTIVITY_START_MARKER,
        ACTIVITY_END_MARKER,
    )
    if updated != readme:
        README_PATH.write_text(updated, encoding="utf-8")


def main():
    if sys.argv[1:] == ["--verify-media"]:
        verify_readme_media(README_PATH.read_text(encoding="utf-8"))
        return
    if sys.argv[1:]:
        raise ValueError(f"Unexpected arguments: {' '.join(sys.argv[1:])}")
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        raise ValueError("GITHUB_TOKEN is required to refresh profile project activity")
    update_readme(token)


if __name__ == "__main__":
    main()
