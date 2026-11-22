"""Every setting the Hub has a default for can be set through the page: on 11/21 tracking.found_down was in the
defaults and not in the page's models, and turning it on through /api/settings left it off without a word."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub.api import checked_settings
from s2i_hub.settings import DEFAULTS


def keys(values, prefix=""):
    found = set()
    for key, value in values.items():
        found.add(prefix + key)
        if isinstance(value, dict):
            found |= keys(value, prefix + key + ".")
    return found


class Models(unittest.TestCase):
    def test_every_default_is_in_the_models(self):
        self.assertEqual(sorted(keys(DEFAULTS) - keys(checked_settings(DEFAULTS))), [])

    def test_a_tracking_switch_can_be_turned_on(self):
        for name, value in DEFAULTS["tracking"].items():
            if isinstance(value, bool):
                changed = checked_settings({**DEFAULTS, "tracking": {**DEFAULTS["tracking"], name: not value}})
                self.assertEqual(changed["tracking"][name], not value, name)


if __name__ == "__main__":
    unittest.main()
