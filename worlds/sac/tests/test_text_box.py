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

    def test_auto_size_and_colour_escapes(self):
        from worlds.sac.constants.text_box import fit_text
        from worlds.sac.constants.text_colours import SacColours

        raw = SacColours.BLUE.wrap("Hello Amondo I heard you like text boxes")
        style, text = fit_text(MULTI_LINE, raw, multiline=True)
        self.assertEqual(text, raw)
        self.assertEqual((style.left, style.right, style.top, style.bottom), (69, 411, 218, 254))
        wrapped, text = fit_text(MULTI_LINE, b"Hello " * 40, multiline=True)
        self.assertEqual(text.count(b"\n"), 2)
        self.assertTrue(text.endswith(b"..."))
        self.assertLessEqual(wrapped.right - wrapped.left, 432)
        self.assertEqual(wrapped.bottom - wrapped.top, 68)

    def test_oversized_word_and_single_line(self):
        from worlds.sac.constants.text_box import fit_text

        style, text = fit_text(SINGLE_LINE, b"W" * 100, multiline=False)
        self.assertLessEqual(style.right - style.left, 432)
        self.assertNotIn(b"\n", text)
        self.assertTrue(text.endswith(b"..."))

    def test_long_word_after_space(self):
        from worlds.sac.constants.text_box import TextBox, fit_text

        style = TextBox(left=0, right=50, top=186, background=0)
        _, text = fit_text(style, b"I mmm", multiline=True)
        self.assertEqual(text, b"I\nmm\nm")

    def test_render_hooks(self):
        from worlds.sac.iso_patcher.layouts import HudLayout
        from worlds.sac.iso_patcher.patches.level_plan import LevelPlan
        from worlds.sac.iso_patcher.toolchain import mips as m
        from worlds.sac.iso_patcher.toolchain.asm import jump, words
        from worlds.sac.iso_patcher.toolchain.image import ModuleImage

        base = 0x400000
        loaded = bytearray(1024)
        for offset, word in ((0x48, jump(0x482E50, True)), (0x64, m.dmove(m.A0, m.S1)),
                             (0x98, jump(0x4897C8, True)), (0xD8, jump(0x4897C8, True))):
            struct.pack_into("<I", loaded, offset, word)
        symbols = {"HUD_RenderOneLiner__Fv": base, "HUD_FontPrintWindowArea__FP20tFontPrintWindowData": 0x482E50}
        plan = LevelPlan(ModuleImage(base, loaded), symbols, 4, False, ModuleArena(base, loaded, 256))
        hud = HudLayout(buffer=1, timer=2, cooldown=3, blink=4, window=5, left=6, right=7, screen=8, palette=9)
        result = box.build_hud_effects(plan, hud)
        state, window, border = plan.arena.patches
        self.assertEqual(result.opening, state.address)
        self.assertEqual(state.replacement[:16], bytes(16))
        self.assertEqual([patch.address - base for patch in plan.patches], [0x48, 0x98, 0xD8])
        self.assertEqual([words(patch.replacement)[0] for patch in plan.patches],
                         [jump(entry.address, True) for entry in (window, border, border)])
        self.assertEqual(words(window.replacement)[-2], jump(0x482E50))
        self.assertEqual(words(border.replacement)[-2], jump(0x4897C8))
