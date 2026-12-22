import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from worlds.sac.constants.text_colours import SacBackgroundColours, SacColours
from worlds.sac.core.iso_helpers import GAME_STATE, IsoHelpers
from worlds.sac.iso_patcher.layouts import HudLayout


class IsoHelpersTests(unittest.TestCase):
    def setUp(self):
        self.pine = Mock()
        self.active = [4, 0xFFFFFFFF, 3]
        self.hud = HudLayout(buffer=0x1000, window=0x1100, palette=0x2000, timer=4, cooldown=8,
                             screen=12, blink=16, left=20, right=24)
        self.layout = SimpleNamespace(hud=self.hud)
        self.iso = IsoHelpers(self.pine, 4, self.layout)

    def test_background_colours(self):
        self.assertEqual({c.name for c in SacBackgroundColours}, {c.name for c in SacColours})
        self.pine.batch_read.side_effect = [[*self.active, 0, 0, 0]] * len(SacBackgroundColours)
        for colour in SacBackgroundColours:
            self.assertEqual(colour >> 24, 0x60)
            self.assertTrue(self.iso.draw_singleline_textbox("Test", background=colour))
            writes, = self.pine.batch_write.call_args.args
            self.assertIn((4, self.hud.window + 0x28, struct.pack("<I", colour)), writes)
        self.pine.read_int32.assert_not_called()

    def test_palette_and_publish_order(self):
        self.pine.batch_read.side_effect = [[*self.active, 0, 0, 0, 0xFFFF0000]]
        self.assertTrue(self.iso.draw_multiline_textbox("A\nB", 120, SacColours.BLUE.code, 5, left=32))
        reads, = self.pine.batch_read.call_args.args
        self.assertEqual(reads, [*GAME_STATE, (4, 12), (4, 4), (4, 8), (4, 0x2024)])
        writes, = self.pine.batch_write.call_args.args
        self.assertEqual(writes[-1], (4, 4, struct.pack("<I", 120)))
        data = {addr: value for _, addr, value in writes}
        self.assertEqual(data[0x1000], b"A\nB\0")
        for offset, value in ((0, 32), (4, 186), (0x10, 0x50005), (0x14, 0x1000), (0x28, 0xFFFF0000)):
            self.assertEqual(data[0x1100 + offset], struct.pack("<I", value))

    def test_busy_or_stale(self):
        self.pine.batch_read.side_effect = [[5, 0xFFFFFFFF, 3, 0, 0, 0], [*self.active, 1, 0, 0],
                                            [*self.active, 0, 30, 0]]
        for _ in range(3):
            self.assertFalse(self.iso.draw_singleline_textbox("test"))
        self.pine.batch_write.assert_not_called()

    def test_hooks(self):
        self.layout.hooks = SimpleNamespace(tables={"pickup": 400}, locations={"pickup": {1: "A", 3: "B"}})
        self.layout.connection_warning = SimpleNamespace(heartbeat=800)
        self.pine.batch_read.side_effect = [[*self.active, 1, 2], self.active]
        self.assertEqual(self.iso.checked_locations(), {"B"})
        self.pine.batch_read.assert_any_call([*GAME_STATE, (1, 401), (1, 403)])
        self.assertTrue(self.iso.renew_heartbeat(120))
        self.pine.write_int32.assert_called_once_with(800, 120)
