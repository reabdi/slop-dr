"""The documentation's relative links and heading anchors must resolve."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGES = [ROOT / "README.md", ROOT / "CONTRIBUTING.md", ROOT / "SECURITY.md", ROOT / "CHANGELOG.md",
         ROOT / "CODE_OF_CONDUCT.md", *sorted((ROOT / "docs").glob("*.md"))]
LINK = re.compile(r"\]\(([^)\s]+)\)")


def _unfenced(text: str) -> list[str]:
    lines, inside = [], False
    for line in text.splitlines():
        if line.startswith("```"):
            inside = not inside
        elif not inside:
            lines.append(line)
    return lines


def _anchors(page: Path) -> set[str]:
    """Heading anchors as GitHub renders them: lower case, punctuation dropped, spaces to hyphens."""
    found = set()
    for line in _unfenced(page.read_text(encoding="utf-8")):
        if line.startswith("#"):
            title = line.lstrip("#").strip().lower()
            found.add(re.sub(r"[^\w\- ]", "", title).replace(" ", "-"))
    return found


class DocsTest(unittest.TestCase):
    def test_pages_exist(self):
        self.assertEqual([p.name for p in PAGES if not p.is_file()], [])

    def test_relative_links_and_anchors_resolve(self):
        broken = []
        for page in PAGES:
            for line in _unfenced(page.read_text(encoding="utf-8")):
                for link in LINK.findall(line):
                    if link.startswith(("http://", "https://", "mailto:", "<")):
                        continue
                    path, _, fragment = link.partition("#")
                    target = (page.parent / path).resolve() if path else page
                    if not target.exists():
                        broken.append(f"{page.relative_to(ROOT)}: {link} (no such file)")
                    elif fragment and target.suffix == ".md" and fragment not in _anchors(target):
                        broken.append(f"{page.relative_to(ROOT)}: {link} (no such heading)")
        self.assertEqual(broken, [])

    def test_every_docs_page_is_linked_from_the_readme(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        missing = [p.name for p in sorted((ROOT / "docs").glob("*.md")) if f"docs/{p.name}" not in readme]
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
