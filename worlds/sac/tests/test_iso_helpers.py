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
                             screen=12, blink=16, left=20, right=24, opening=0x3000)
        self.layout = SimpleNamespace(hud=self.hud)
        self.iso = IsoHelpers(self.pine, 4, self.layout)

    def test_background_colours(self):
        self.assertEqual({c.name for c in SacBackgroundColours}, {c.name for c in SacColours})
        self.pine.batch_read.side_effect = [[*self.active, 0, 0, 0, 0]] * len(SacBackgroundColours)
        for colour in SacBackgroundColours:
            self.assertEqual(colour >> 24, 0x60)
            self.assertTrue(self.iso.draw_singleline_textbox("Test", background=colour))
            writes, = self.pine.batch_write.call_args.args
            self.assertIn((4, self.hud.window + 0x28, struct.pack("<I", colour)), writes)
        self.pine.read_int32.assert_not_called()

    def test_palette_and_publish_order(self):
        self.pine.batch_read.side_effect = [[*self.active, 0, 0, 0, 0, 0xFFFF0000]]
        self.assertTrue(self.iso.draw_multiline_textbox("A\nB", 120, SacColours.BLUE.code, 5, left=32))
        reads, = self.pine.batch_read.call_args.args
        self.assertEqual(reads, [*GAME_STATE, (4, 12), (4, 4), (4, 8), (1, 0x1153), (4, 0x2024)])
        writes, = self.pine.batch_write.call_args.args
        self.assertEqual(writes[-1], (4, 4, struct.pack("<I", 120)))
        data = {addr: value for _, addr, value in writes}
        self.assertEqual(data[0x1000], b"A\nB\0")
        for offset, value in ((0, 32), (4, 208), (0x10, 0x50005), (0x14, 0x1000), (0x28, 0xFFFF0000)):
            self.assertEqual(data[0x1100 + offset], struct.pack("<I", value))

    def test_borders_and_opening(self):
        self.pine.batch_read.side_effect = [[*self.active, 0, 0, 0, 0]] * 2
        self.assertTrue(self.iso.draw_multiline_textbox("A\nB\nC", borders=True))
        data = {addr: value for _, addr, value in self.pine.batch_write.call_args.args[0]}
        self.assertEqual(data[self.hud.left], struct.pack("<I", 0x37D))
        self.assertEqual(data[self.hud.right], struct.pack("<I", 0x37F))
        self.assertEqual(data[0x3000], struct.pack("<I", 8))
        self.assertEqual(data[0x3004], struct.pack("<I", 0x3FE60000))
        self.assertTrue(self.iso.draw_multiline_textbox("Short", animate=False))
        data = {addr: value for _, addr, value in self.pine.batch_write.call_args.args[0]}
        self.assertEqual(data[self.hud.left], b"\xff" * 4)
        self.assertEqual(data[0x3000], bytes(4))
        self.assertEqual(data[0x3004], bytes(4))
        self.assertEqual(data[0x1104], struct.pack("<I", 218))

    def test_busy_or_stale(self):
        self.pine.batch_read.side_effect = [[5, 0xFFFFFFFF, 3, 0, 0, 0, 0], [*self.active, 1, 0, 0, 0],
                                            [*self.active, 0, 30, 0, 0]]
        for _ in range(3):
            self.assertFalse(self.iso.draw_singleline_textbox("test"))
        self.pine.batch_write.assert_not_called()

    def test_replace_keeps_box_open(self):
        tag = 0xA7
        self.pine.batch_read.side_effect = [[*self.active, 0, 100, 0, tag], [*self.active, 0, 40, 0, 0],
                                            [*self.active, 0, 40, 0, tag]]
        self.assertFalse(self.iso.draw_multiline_textbox("Next", 240, replace_within=60))
        self.assertFalse(self.iso.draw_multiline_textbox("Next", 240, replace_within=60))
        self.pine.batch_write.assert_not_called()
        self.assertTrue(self.iso.draw_multiline_textbox("Next", 240, replace_within=60))
        data = {addr: value for _, addr, value in self.pine.batch_write.call_args.args[0]}
        self.assertEqual(data[0x3000], bytes(4))
        self.assertEqual(data[self.hud.timer], struct.pack("<I", 240))

    def test_hooks(self):
        self.layout.hooks = SimpleNamespace(tables={"pickup": 400}, locations={"pickup": {1: "A", 3: "B"}})
        self.layout.connection_warning = SimpleNamespace(heartbeat=800)
        self.pine.batch_read.side_effect = [[*self.active, 1, 2], self.active]
        self.assertEqual(self.iso.checked_locations(), {"B"})
        self.pine.batch_read.assert_any_call([*GAME_STATE, (1, 401), (1, 403)])
        self.assertTrue(self.iso.renew_heartbeat(120))
        self.pine.write_int32.assert_called_once_with(800, 120)

    def test_prepare_level(self):
        self.layout.hooks = SimpleNamespace(
            tables={"pickup": 400, "vendor": 500, "titan": 600},
            locations={"pickup": {1: "A"}, "vendor": {2: "Shop", 3: "Not in world"}, "titan": {0: "Titan"}},
            entitlement_table=700)
        self.iso.prepare_level({0: True, 5: False}, available={"Shop", "Titan"})
        writes, = self.pine.batch_write.call_args.args
        data = {address: value for _, address, value in writes}
        self.assertEqual((data[401], data[502], data[503], data[600]), (b"\1", b"\1", b"\2", b"\3"))
        table = b"".join(data[700 + i] for i in range(41))
        self.assertEqual(table[:6], b"\2\0\0\0\0\1")
        self.assertEqual(table[40], 0)
        self.pine.batch_read.assert_not_called()

    def test_omni_key_location(self):
        self.layout.hooks = SimpleNamespace(tables={"pickup": 400}, locations={"pickup": {1: "A"}}, omni_address=900)
        self.pine.batch_read.side_effect = [[*self.active, 2, 1], [*self.active, 0, 2]]
        self.assertEqual(self.iso.checked_locations("Omni"), {"A", "Omni"})
        self.pine.batch_read.assert_called_with([*GAME_STATE, (1, 401), (1, 901)])
        self.assertEqual(self.iso.checked_locations("Omni"), set())

    def test_sync_items(self):
        self.layout.hooks = SimpleNamespace(entitlement_table=700, gadget_base=0x10000)
        table = [0] * 41
        self.pine.batch_read.side_effect = [[*self.active, *table], [*self.active, *table[:40], 1]]
        self.assertFalse(self.iso.sync_items({2: True}))
        self.pine.batch_write.assert_not_called()
        self.assertTrue(self.iso.sync_items({2: True, 3: False}))
        writes, = self.pine.batch_write.call_args.args
        self.assertEqual(writes, [(1, 702, b"\2"), (1, 703, b"\1"),
                                  (4, 0x10000 + 2 * 0x74 + 0x70, struct.pack("<I", 1)),
                                  (4, 0x10000 + 3 * 0x74 + 0x70, struct.pack("<I", 0))])

    def test_mission_completed(self):
        self.layout.mission_travel = SimpleNamespace(completion_mailbox=800)
        self.pine.batch_read.side_effect = [[*self.active, 0], [*self.active, 1]]
        self.assertFalse(self.iso.mission_completed())
        self.pine.write_int32.assert_not_called()
        self.assertTrue(self.iso.mission_completed())
        self.pine.write_int32.assert_called_once_with(800, 0)
        self.layout.mission_travel = None
        self.assertFalse(self.iso.mission_completed())
