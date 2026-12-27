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
    render_projects,
    replace_projects_section,
    update_readme,
    validate_demo_url,
    verify_readme_media,
)


class SyncProfileTests(unittest.TestCase):
    def test_replace_projects_section_preserves_unmanaged_content(self):
        readme = (
            "Intro\n<!-- AUTO:START -->old<!-- AUTO:END -->\nOutro"
        )

        updated = replace_projects_section(readme, "## Project")

        self.assertEqual(
            updated,
            "Intro\n<!-- AUTO:START -->\n## Project\n"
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

    def test_project_list_renders_responsive_links_and_summaries(self):
        projects = [
            {"repo": "learn-MCP", "architecture": "MCP server."},
            {"repo": "game-master-agent", "architecture": "AI game master."},
        ]
        repositories = {
            "learn-MCP": {
                "name": "learn-MCP",
                "homepage": "https://agentfactory.panaversity.org/building-ai-workers/overview/",
            },
            "game-master-agent": {"name": "game-master-agent", "homepage": ""},
        }

        with patch("sync_profile.validate_demo_url", side_effect=lambda url: url):
            rendered = render_projects(projects, repositories)

        self.assertIn("### [learn-MCP](https://github.com/laiqa94/learn-MCP)", rendered)
        self.assertIn("MCP server.", rendered)
        self.assertIn("[Project site](https://agentfactory.panaversity.org/", rendered)
        self.assertIn("### [game-master-agent]", rendered)
        self.assertIn("[Repository](https://github.com/laiqa94/game-master-agent)", rendered)
        self.assertNotIn("| Project |", rendered)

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
            }
            for project in projects
        }

        with tempfile.TemporaryDirectory() as directory:
            project_path = Path(directory) / "projects.json"
            readme_path = Path(directory) / "README.md"
            project_path.write_text(json.dumps(projects), encoding="utf-8")
            readme_path.write_text(
                "Intro\n<!-- AUTO:START -->old<!-- AUTO:END -->\nOutro",
                encoding="utf-8",
            )
            with (
                patch.object(sync_profile, "PROJECTS_PATH", project_path),
                patch.object(sync_profile, "README_PATH", readme_path),
                patch.object(
                    sync_profile,
                    "request_json",
                    side_effect=lambda url, _: repositories[url.rsplit("/", 1)[-1]],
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
            self.assertIn("### [learn-MCP]", updated)
            self.assertIn("MCP server.", updated)
            self.assertNotIn("| Project |", updated)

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
