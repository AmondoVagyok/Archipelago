import os
import unittest
from pathlib import Path

from ..constants import CASE_MODULES, SACCases
from ..core.patches.snr2 import SNR2Module, resident_exports
from ..patcher.filenames import EXECUTABLE, MODULE_FILES
from ..patcher.iso import ISOImage
from .mips_cpu import CPU
from .test_runtime import Memory


class VendorIconAssetTests(unittest.TestCase):

    @unittest.skipUnless(os.environ.get("SAC_TEST_ISO") and os.environ.get("SAC_TEST_BUILD"),
                         "Requires clean ISO and compiled modules")
    def test_countess_villa_shop_icon_and_restore(self):
        module = CASE_MODULES[SACCases.COUNTESS_VILLA]
        base = 0x400000
        with Path(os.environ["SAC_TEST_ISO"]).open("rb") as stream:
            iso = ISOImage(stream)
            imports = resident_exports(iso.read_file(EXECUTABLE))
            clean, symbols = SNR2Module(iso.read_file(MODULE_FILES[module])).relocate(base, imports)
        lookup = symbols["GetIconTextureID__14DrawObjManagerUi"]
        offset = lookup - base
        table = (int.from_bytes(clean[offset:offset + 2], "little") << 16) + int.from_bytes(
            clean[offset + 8:offset + 10], "little", signed=True)
        compiled = Path(os.environ["SAC_TEST_BUILD"], f"module-{module}.rel").read_bytes()
        loaded, symbols = SNR2Module(compiled).relocate(base, imports)
        memory = Memory()
        memory.write_bytes(base, loaded)
        texture, image = 0x150000, 0x160000
        memory.write_int32(table + 73 * 8 + 4, texture)
        memory.write_int32(texture + 0x34, 0x00200020)
        memory.write_int32(texture + 0x58, image)
        memory.write_int32(texture + 0x98, image + 1024)
        retail = bytes(range(256)) * 8
        memory.write_bytes(image, retail)
        root = Path(__file__).parents[1] / "icon"
        icon = (root / "archipelago-icon.indices").read_bytes() + (root / "archipelago-icon.clut").read_bytes()
        for screen, expected in ((8, icon), (0, retail), (16, icon), (0, retail)):
            memory.write_int32(symbols["g_PauseModeData"] + 12, screen)
            cpu = CPU(memory)
            cpu.r[4] = 73
            cpu.run(symbols["GetIconTextureID__14DrawObjManagerUi"], max_steps=10000)
            self.assertEqual(cpu.r[2], texture)
            self.assertEqual(memory.read_bytes(image, 2048), expected)

    def test_native_asset_sizes_and_alpha(self):
        root = Path(__file__).parents[1] / "icon"
        indices = (root / "archipelago-icon.indices").read_bytes()
        palette = (root / "archipelago-icon.clut").read_bytes()
        self.assertEqual(len(indices),1024)
        self.assertEqual(len(palette),1024)
        self.assertLessEqual(max(palette[3::4]),128)
        self.assertIn(0,palette[3::4])
