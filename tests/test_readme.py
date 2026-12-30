"""Guard the paths GitHub resolves from a fresh checkout, including case."""
from pathlib import Path
import re
import unittest
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]


class ProjectPages(unittest.TestCase):
    def test_local_destinations(self):
        for name in ("README.md", "README.en.md", "README_zh.md", "CONTRIBUTING.md",
                     "CHANGELOG.md", "docs/README.md", "docs/screenshots.md"):
            page = ROOT / name
            source = page.read_text(encoding="utf8")
            for link in re.findall(r'(?:\]\(|(?:src|href)=")([^)"\s]+)', source):
                target = urlsplit(link)
                if target.scheme or not target.path:
                    continue
                with self.subTest(page=name, href=link):
                    path = (page.parent / unquote(target.path)).resolve()
                    relative = path.relative_to(ROOT)
                    here = ROOT
                    for part in relative.parts:
                        self.assertIn(part, {p.name for p in here.iterdir()})
                        here = here / part

    def test_product_tour_in_both_languages(self):
        for name in ("README.md", "README.en.md"):
            text = (ROOT / name).read_text(encoding="utf8")
            images = re.findall(r'docs/screenshots/([\w-]+\.png)', text)
            self.assertEqual(set(images), {"studio.png", "journal.png", "recall.png",
                                           "preference.png", "plan.png"})
            for image in images:
                with (ROOT / "docs" / "screenshots" / image).open("rb") as f:
                    self.assertEqual(f.read(8), b"\x89PNG\r\n\x1a\n")
            self.assertLess(text.index("docs/screenshots/"), text.index("python -m firefly"))
