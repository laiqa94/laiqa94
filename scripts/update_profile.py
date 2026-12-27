#!/usr/bin/env python3
"""Refresh the profile README from GitHub's public REST API."""

import html
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
USERNAME = "laiqa94"
API_ROOT = "https://api.github.com"
API_VERSION = "2022-11-28"
PROJECTS_PATH = ROOT / ".github" / "featured-projects.json"
README_PATH = ROOT / "README.md"
MARKERS = {
    "stats": ("<!-- profile-stats:start -->", "<!-- profile-stats:end -->"),
    "projects": ("<!-- profile-projects:start -->", "<!-- profile-projects:end -->"),
    "tech": ("<!-- profile-tech:start -->", "<!-- profile-tech:end -->"),
}


def request_json(url, token):
    request = Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": API_VERSION,
            "User-Agent": "laiqa94-profile-readme",
        },
    )
    with urlopen(request, timeout=30) as response:
        return json.load(response), response.headers.get("Link", "")


def fetch_pages(path, token, empty_repository_ok=False):
    url = f"{API_ROOT}{path}"
    items = []
    while url:
        try:
            page, link_header = request_json(url, token)
        except HTTPError as error:
            if empty_repository_ok and error.code == 409:
                return []
            raise
        if not isinstance(page, list):
            raise ValueError(f"Expected a list response from {url}")
        items.extend(page)
        next_link = re.search(r'<([^>]+)>;\s*rel="next"', link_header)
        url = next_link.group(1) if next_link else ""
    return items


def markdown_cell(value):
    value = re.sub(r"\s+", " ", str(value))
    return value.replace("\\", "\\\\").replace("|", "\\|").strip()


def replace_section(readme, section, content):
    start, end = MARKERS[section]
    pattern = re.compile(re.escape(start) + r".*?" + re.escape(end), re.DOTALL)
    replacement = f"{start}\n{content}\n{end}"
    updated, count = pattern.subn(lambda _: replacement, readme)
    if count != 1:
        raise ValueError(f"Expected exactly one managed {section} section, found {count}")
    return updated


def render_stats(user, repositories, commits, updated_at):
    total_stars = sum(repository["stargazers_count"] for repository in repositories)
    rows = [
        ("Public repositories", user["public_repos"]),
        ("Stars across public repositories", total_stars),
        ("Followers", user["followers"]),
        ("Commits in the last 7 days", commits),
        ("Updated", updated_at.strftime("%Y-%m-%d UTC")),
    ]
    return "\n".join(
        ["| Metric | Value |", "|:--|--:|"]
        + [f"| {label} | {value} |" for label, value in rows]
    )


def render_projects(projects):
    rows = [
        "| Project | Focus | Language | Stars |",
        "|:--|:--|:--|--:|",
    ]
    for project in projects:
        name = markdown_cell(project["name"]).replace("[", "\\[").replace("]", "\\]")
        url = project["html_url"]
        summary = markdown_cell(project["summary"])
        language = markdown_cell(project["language"] or "—")
        rows.append(
            f"| [{name}]({url}) | {summary} | {language} | {project['stargazers_count']} |"
        )
    return "\n".join(rows)


def render_tech(projects):
    languages = sorted(
        {project["language"] for project in projects if project["language"]},
        key=str.casefold,
    )
    if not languages:
        return "No primary languages reported for featured projects yet."
    badges = (f"<code>{html.escape(language)}</code>" for language in languages)
    return " · ".join(badges)


def update_readme(token):
    with PROJECTS_PATH.open(encoding="utf-8") as project_file:
        configured_projects = json.load(project_file)
    if not isinstance(configured_projects, list) or not configured_projects:
        raise ValueError(f"{PROJECTS_PATH} must contain a non-empty project list")

    user, _ = request_json(f"{API_ROOT}/users/{USERNAME}", token)
    repositories = fetch_pages(
        f"/users/{USERNAME}/repos?per_page=100&sort=pushed", token
    )
    repositories_by_name = {
        repository["name"].casefold(): repository for repository in repositories
    }
    selected_projects = []
    for configured in configured_projects:
        name = configured.get("repo", "")
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", name):
            raise ValueError(f"Invalid featured repository name: {name!r}")
        repository = repositories_by_name.get(name.casefold())
        if repository is None:
            raise ValueError(f"Featured repository not found: {USERNAME}/{name}")
        selected_projects.append(
            {
                "name": repository["name"],
                "html_url": repository["html_url"],
                "summary": configured["summary"],
                "language": repository["language"],
                "stargazers_count": repository["stargazers_count"],
            }
        )

    now = datetime.now(timezone.utc)
    since = now - timedelta(days=7)
    since_text = since.isoformat(timespec="seconds").replace("+00:00", "Z")
    weekly_commits = 0
    for repository in repositories:
        pushed_at = repository.get("pushed_at")
        if not pushed_at or datetime.fromisoformat(pushed_at.replace("Z", "+00:00")) < since:
            continue
        query = urlencode(
            {"author": USERNAME, "since": since_text, "per_page": 100}
        )
        commits = fetch_pages(
            f"/repos/{USERNAME}/{repository['name']}/commits?{query}",
            token,
            empty_repository_ok=True,
        )
        weekly_commits += len(commits)

    readme = README_PATH.read_text(encoding="utf-8")
    readme = replace_section(
        readme, "stats", render_stats(user, repositories, weekly_commits, now)
    )
    readme = replace_section(readme, "projects", render_projects(selected_projects))
    readme = replace_section(readme, "tech", render_tech(selected_projects))
    README_PATH.write_text(readme, encoding="utf-8")


def main():
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        raise ValueError("GITHUB_TOKEN is required to refresh the profile README")
    update_readme(token)


if __name__ == "__main__":
    main()
