import struct
import unittest
from types import SimpleNamespace

from worlds.sac.constants import MULTI_LINE, SINGLE_LINE
from worlds.sac.iso_patcher.patches import text_box as box
from worlds.sac.iso_patcher.toolchain.module_arena import ModuleArena


class TextBoxTests(unittest.TestCase):
    def test_native_window_presets(self):
        for style, top, colour in ((SINGLE_LINE, 218, 0x60201810), (MULTI_LINE, 186, 0x60401040)):
            data = style.window()
            self.assertEqual(struct.unpack_from("<4i2h", data), (24, top, 456, 254, 8, 8))
            self.assertEqual(data[0x20] & 0xC0, 0x80)
            self.assertEqual(struct.unpack_from("<I", data, 0x28)[0], colour)

    def test_callable(self):
        arena = ModuleArena(0x400000, bytes(512), 128)
        plan = SimpleNamespace(arena=arena, symbols={"HUD_FontPrintWindowArea__FP20tFontPrintWindowData": 0x482E50})
        entry = box.build_text_box(plan, left=32, background=123)
        window, code = arena.patches
        self.assertEqual(entry, code.address)
        self.assertEqual(struct.unpack_from("<I", window.replacement)[0], 32)
        self.assertEqual(struct.unpack_from("<I", window.replacement, 0x28)[0], 123)
        self.assertEqual(struct.unpack("<5I", code.replacement),
                         (0x3C080040, 0x35080080, 0xAD040014, 0x08120B94, 0x01002021))
