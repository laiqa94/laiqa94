import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from update_profile import render_projects, render_tech, replace_section


class UpdateProfileTests(unittest.TestCase):
    def test_replace_section_preserves_unmanaged_content(self):
        readme = "Intro\n<!-- profile-stats:start -->old<!-- profile-stats:end -->\nOutro"

        updated = replace_section(readme, "stats", "| Metric | Value |")

        self.assertEqual(
            updated,
            "Intro\n<!-- profile-stats:start -->\n| Metric | Value |\n"
            "<!-- profile-stats:end -->\nOutro",
        )

    def test_replace_section_rejects_missing_marker_pair(self):
        with self.assertRaisesRegex(ValueError, "found 0"):
            replace_section("No managed section", "stats", "content")

    def test_project_table_escapes_markdown_cells(self):
        project = {
            "name": "Example",
            "html_url": "https://github.com/laiqa94/Example",
            "summary": "A first line\nwith | separators",
            "language": None,
            "stargazers_count": 2,
        }

        table = render_projects([project])

        self.assertIn("A first line with \\| separators", table)
        self.assertIn("[Example](https://github.com/laiqa94/Example)", table)
        self.assertIn("| — | 2 |", table)

    def test_tech_badges_are_unique_sorted_and_html_escaped(self):
        projects = [
            {"language": "Python"},
            {"language": "TypeScript"},
            {"language": "Python"},
            {"language": "<script>"},
            {"language": None},
        ]

        self.assertEqual(
            render_tech(projects),
            "<code>&lt;script&gt;</code> · <code>Python</code> · "
            "<code>TypeScript</code>",
        )


if __name__ == "__main__":
    unittest.main()
