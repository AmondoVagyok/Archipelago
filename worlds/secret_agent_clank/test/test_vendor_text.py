import unittest

from ..constants import SacColours
from ..core.patches.vendor_text import VendorTextLayout


class VendorTextTests(unittest.TestCase):

    def test_text_is_bounded_and_cannot_inject_native_color_codes(self):
        data = VendorTextLayout._text("X\x90\x03" + "A" * 200, 96)
        self.assertEqual(len(data), 96)
        self.assertEqual(data[-1], 0)
        self.assertNotIn(b"\x90", data)

    def test_progression_color_prefix_and_white_reset(self):
        orange = VendorTextLayout._text("Reward", 96, colour=SacColours.ORANGE)
        white = VendorTextLayout._text("Reward", 96, colour=SacColours.WHITE)
        self.assertTrue(orange.startswith(SacColours.ORANGE.wrap("Reward") + b"\0"))
        self.assertTrue(white.startswith(SacColours.WHITE.wrap("Reward") + b"\0"))
