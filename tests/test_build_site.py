from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_site  # noqa: E402


class HomepageCanonicalTests(unittest.TestCase):
    def test_homepage_metadata_uses_configured_site_url(self):
        html = (
            '<link rel="canonical" href="https://offgoal.example/">'
            '<meta property="og:image" content="https://offgoal.example/assets/og/default.png">'
            '"url": "https://offgoal.example/"'
        )
        result = build_site.rewrite_home_site_urls(html, "https://zaon-1.github.io/off-goal")
        self.assertNotIn("offgoal.example", result)
        self.assertEqual(result.count("https://zaon-1.github.io/off-goal"), 3)


if __name__ == "__main__":
    unittest.main()
