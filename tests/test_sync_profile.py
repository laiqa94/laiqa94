import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import sync_profile
from sync_profile import (
    get_public_repositories,
    render_stats,
    render_tech_badges,
    replace_projects_section,
    update_readme,
    validate_demo_url,
    verify_readme_media,
    weekly_activity,
)


class SyncProfileTests(unittest.TestCase):
    def test_public_repository_fetch_skips_profile_forks_and_archives(self):
        first_page = [
            {
                "name": f"project-{index}",
                "fork": False,
                "archived": False,
            }
            for index in range(100)
        ]
        second_page = [
            {"name": "laiqa94", "fork": False, "archived": False},
            {"name": "fork", "fork": True, "archived": False},
            {"name": "archived", "fork": False, "archived": True},
            {"name": "last-project", "fork": False, "archived": False},
        ]
        with patch(
            "sync_profile.request_json",
            side_effect=[first_page, second_page],
        ) as request:
            repositories = get_public_repositories("token")

        self.assertEqual(len(repositories), 101)
        self.assertEqual(repositories[-1]["name"], "last-project")
        self.assertEqual(request.call_count, 2)

    def test_weekly_activity_counts_recent_events_and_skips_older_events(self):
        now = sync_profile.datetime(2026, 12, 27, tzinfo=sync_profile.timezone.utc)
        events = [
            {
                "type": "PushEvent",
                "created_at": "2026-12-26T00:00:00Z",
                "payload": {"size": 3},
            },
            {"type": "PullRequestEvent", "created_at": "2026-12-25T00:00:00Z"},
            {"type": "IssueCommentEvent", "created_at": "2026-12-24T00:00:00Z"},
            {
                "type": "IssuesEvent",
                "created_at": "2026-12-18T00:00:00Z",
            },
        ]

        self.assertEqual(
            weekly_activity(events, now),
            {
                "commits": 3,
                "pull requests": 1,
                "issue / PR comments": 1,
            },
        )

    def test_profile_stats_and_language_tags_use_public_repository_data(self):
        repositories = [
            {
                "name": "frontend",
                "language": "TypeScript",
                "stargazers_count": 2,
                "forks_count": 1,
            },
            {
                "name": "service",
                "language": "Python",
                "stargazers_count": 3,
                "forks_count": 0,
            },
            {
                "name": "another-frontend",
                "language": "TypeScript",
                "stargazers_count": 0,
                "forks_count": 2,
            },
        ]

        self.assertEqual(
            render_stats(repositories),
            "| Public projects | Stars | Forks |\n|--:|--:|--:|\n| 3 | 5 | 3 |",
        )
        self.assertEqual(
            render_tech_badges(repositories),
            "<code>TypeScript</code> <code>Python</code>",
        )

    def test_replace_projects_section_preserves_unmanaged_content(self):
        readme = (
            "Intro\n<!-- AUTO:START -->old<!-- AUTO:END -->\nOutro"
        )

        updated = replace_projects_section(readme, "| Project |")

        self.assertEqual(
            updated,
            "Intro\n<!-- AUTO:START -->\n| Project |\n"
            "<!-- AUTO:END -->\nOutro",
        )

    def test_replace_projects_section_rejects_missing_or_duplicate_markers(self):
        for readme, count in (
            ("No managed section", 0),
            (
                "<!-- AUTO:START -->a<!-- AUTO:END -->"
                "<!-- AUTO:START -->b<!-- AUTO:END -->",
                2,
            ),
        ):
            with self.subTest(count=count):
                with self.assertRaisesRegex(ValueError, f"found {count}"):
                    replace_projects_section(readme, "content")

    def test_demo_probe_omits_gone_links_and_rejects_unsafe_schemes(self):
        error = HTTPError("https://example.com", 404, "gone", {}, None)
        with patch("sync_profile.urlopen", side_effect=error):
            self.assertIsNone(validate_demo_url("https://example.com"))

        method_not_allowed = HTTPError("https://example.com", 405, "method", {}, None)
        gone = HTTPError("https://example.com", 410, "gone", {}, None)
        with patch("sync_profile.urlopen", side_effect=[method_not_allowed, gone]):
            self.assertIsNone(validate_demo_url("https://example.com"))

        for url in ("http://example.com", "https://user@example.com"):
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    validate_demo_url(url)

    def test_update_readme_is_idempotent_and_preserves_unmanaged_content(self):
        projects = [
            {"repo": "learn-MCP", "architecture": "MCP server."},
            {"repo": "todo-app", "architecture": "Typed web app."},
            {"repo": "ai-book", "architecture": "Modular learning platform."},
        ]
        repositories = {
            project["repo"]: {
                "name": project["repo"],
                "owner": {"login": "laiqa94"},
                "private": False,
                "archived": False,
                "pushed_at": "2026-12-26T00:00:00Z",
                "homepage": "",
                "language": "Python",
                "stargazers_count": 1,
                "forks_count": 0,
            }
            for project in projects
        }
        public_repositories = [
            {
                "name": "public-app",
                "fork": False,
                "archived": False,
                "language": "Python",
                "stargazers_count": 2,
                "forks_count": 1,
            }
        ]

        def mock_request(url, _):
            if "/users/laiqa94/repos?" in url:
                return public_repositories
            if "/users/laiqa94/events?" in url:
                return []
            return repositories[url.rsplit("/", 1)[-1]]

        with tempfile.TemporaryDirectory() as directory:
            project_path = Path(directory) / "projects.json"
            readme_path = Path(directory) / "README.md"
            project_path.write_text(json.dumps(projects), encoding="utf-8")
            readme_path.write_text(
                "Intro\n<!-- AUTO:START -->old<!-- AUTO:END -->\n"
                "<!-- TECH:START -->old<!-- TECH:END -->\n"
                "<!-- STATS:START -->old<!-- STATS:END -->\n"
                "<!-- ACTIVITY:START -->old<!-- ACTIVITY:END -->\nOutro",
                encoding="utf-8",
            )
            with (
                patch.object(sync_profile, "PROJECTS_PATH", project_path),
                patch.object(sync_profile, "README_PATH", readme_path),
                patch.object(
                    sync_profile,
                    "request_json",
                    side_effect=mock_request,
                ),
            ):
                update_readme("token")
                updated = readme_path.read_text(encoding="utf-8")
                written_at = readme_path.stat().st_mtime_ns
                update_readme("token")

            self.assertEqual(readme_path.read_text(encoding="utf-8"), updated)
            self.assertEqual(readme_path.stat().st_mtime_ns, written_at)
            self.assertTrue(updated.startswith("Intro\n"))
            self.assertTrue(updated.endswith("\nOutro"))
            self.assertIn("| Project | Architecture | Live demo | Repository |", updated)
            self.assertIn(
                "| learn-MCP | MCP server. | — | "
                "[repo](https://github.com/laiqa94/learn-MCP) |",
                updated,
            )
            self.assertIn("| 1 | 2 | 1 |", updated)
            self.assertIn("<code>Python</code>", updated)
            self.assertIn("| Commits | 0 |", updated)

    def test_media_verification_accepts_local_assets_and_rejects_missing_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "assets").mkdir()
            (root / "assets" / "mark.svg").write_text("<svg/>", encoding="utf-8")
            with patch.object(sync_profile, "ROOT", root):
                verify_readme_media('<img src="assets/mark.svg">')
                with self.assertRaisesRegex(ValueError, "does not exist"):
                    verify_readme_media("![badge](assets/missing.svg)")

    def test_media_verification_rejects_broken_remote_badges(self):
        error = HTTPError("https://example.com/badge.svg", 404, "gone", {}, None)
        with patch("sync_profile.urlopen", side_effect=error):
            with self.assertRaisesRegex(ValueError, "HTTP 404"):
                verify_readme_media("![badge](https://example.com/badge.svg)")


if __name__ == "__main__":
    unittest.main()
