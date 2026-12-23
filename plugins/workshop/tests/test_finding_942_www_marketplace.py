"""A newer plugin is named where its marketplace was added by a www.github.com URL."""

import isolation  # noqa: F401
import json
import unittest

from test_focus import World, plugin


class WwwMarketplace(World):
    def test_a_marketplace_added_by_a_www_url_is_matched_to_its_repo(self):
        plugin(self, "1.1.0")
        known = self.root / "claude" / "plugins" / "known_marketplaces.json"
        known.write_text(json.dumps({"m": {"source": {"source": "git", "url": "https://www.github.com/o/r.git"}}}), encoding="utf-8")
        self.assertIn("claude plugin update p@m", self.said("old_plugins"))


if __name__ == "__main__":
    unittest.main()
