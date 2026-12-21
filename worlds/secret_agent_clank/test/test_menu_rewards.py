import os
import unittest
from pathlib import Path
from types import SimpleNamespace

from ..client.vendor_scouts import VendorScouts
from ..constants import (
    GADGETBOT_CHALLENGE_FLAGS,
    SPECIAL_CHALLENGE_FLAGS,
    SACCases,
    SacColours,
    SACGadgetbotChallengeLocations,
    SACRatchetChallengeLocations,
    SACSpecialChallengeLocations,
    stealth_location_name,
)
from ..constants.ratchet_challenges import TREEHOUSE_CHALLENGES
from ..core.menu_rewards import CHALLENGES, MenuRewards, case_summary
from ..core.patches.snr2 import SNR2Module, resident_exports
from ..locations import CASE_REGIONS, LOCATION_NAME_TO_ID, RATCHET_CHALLENGE_LOCATIONS
from ..patcher.filenames import EXECUTABLE, MODULE_FILES
from ..patcher.iso import ISOImage
from .mips_cpu import CPU
from .test_runtime import Memory

_PALETTE = {
    SacColours.RED: "ff0000ff",
    SacColours.BLUE: "0000ffff",
    SacColours.GREEN: "00ff00ff",
    SacColours.ORANGE: "ff8000ff",
    SacColours.PURPLE: "800080ff",
    SacColours.BROWN: "804000ff",
    SacColours.WHITE: "ffffffff",
    SacColours.YELLOW: "ffff00ff",
}


def _count(colour, text):
    return colour.wrap(text)


class MenuRewardTests(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("SAC_TEST_ISO"), "Requires the clean USA ISO")
    def test_case_colours_match_fixed_game_palette(self):
        with Path(os.environ["SAC_TEST_ISO"]).open("rb") as stream:
            iso = ISOImage(stream)
            imports = resident_exports(iso.read_file(EXECUTABLE))
            for module, filename in MODULE_FILES.items():
                if not module:
                    continue
                loaded, symbols = SNR2Module(iso.read_file(filename)).relocate(0x400000, imports)
                palette = symbols["HUD_gFontColorEntry"] - 0x400000
                for colour, rgba in _PALETTE.items():
                    with self.subTest(module=module, colour=colour.name):
                        start = palette + (colour - 1) * 4
                        self.assertEqual(loaded[start:start + 4], bytes.fromhex(rgba))

    @unittest.skipUnless(os.environ.get("SAC_TEST_ISO") and os.environ.get("SAC_TEST_BUILD"),
                         "Requires compiled SAC modules and clean ISO")
    def test_challenge_menus_offer_all_rows(self):
        root = Path(os.environ["SAC_TEST_BUILD"])
        with Path(os.environ["SAC_TEST_ISO"]).open("rb") as stream:
            imports = resident_exports(ISOImage(stream).read_file(EXECUTABLE))
        for module in MODULE_FILES:
            if not module:
                continue
            with self.subTest(module=module):
                memory = Memory()
                loaded, symbols = SNR2Module((root / f"module-{module}.rel").read_bytes()).relocate(
                    0x300000, imports)
                memory.write_bytes(0x300000, loaded)
                for menu, offsets, expected in (
                    ("RATCHETARENA", (0x29C, 0x31C, 0x388, 0x4D0), 1),
                    ("GADGETBOTARENA", (0x304, 0x37C, 0x3E0, 0x498), 0),
                    ("VEHICLECHALLENGES", (0x314, 0x38C, 0x3F0, 0x4A8), 0),
                ):
                    init = symbols[f"SCRN{menu}_Init__Fv"]
                    if menu == "RATCHETARENA":
                        self.assertEqual((memory.read_int32(init + 0x190) & 0x3FFFFFF) << 2,
                                         symbols["Arena_GetTotalChallengeCount__Fi"])
                    for offset in offsets:
                        instruction = memory.read_int32(init + offset)
                        self.assertEqual(instruction >> 26, 3)
                        cpu = CPU(memory)
                        cpu.r[2] = 1 - expected
                        cpu.run((instruction & 0x3FFFFFF) << 2)
                        self.assertEqual(cpu.r[2], expected)
                        self.assertEqual(memory.writes, [])

    def test_treehouse_summary_only_counts_enabled_challenges(self):
        names = set(TREEHOUSE_CHALLENGES.values())
        self.assertEqual(case_summary(SACCases.HIGH_TREEHOUSE, set(), set()), b"")
        summary = case_summary(SACCases.HIGH_TREEHOUSE, names, {next(iter(names))})
        self.assertIn(b"1/5 checks", summary)
        self.assertIn(b"Challenges", summary)

    def test_description_ids_cover_each_challenge_once(self):
        names = set(RATCHET_CHALLENGE_LOCATIONS) | set(GADGETBOT_CHALLENGE_FLAGS) | set(SPECIAL_CHALLENGE_FLAGS)
        self.assertCountEqual(CHALLENGES.values(), names)
        self.assertEqual(CHALLENGES[0x3FD], SACRatchetChallengeLocations.MAX_SECURITY_CELLS_KARMIC_BREAKDOWN)
        self.assertEqual(CHALLENGES[0x120B], SACGadgetbotChallengeLocations.BULKHEAD_LOCK_MISSION_POSSIBLE)
        self.assertEqual(CHALLENGES[0x121C], SACSpecialChallengeLocations.DAMS_EDGE_HYDRANO_VEHICLE_RUSH_HOUR)

    def test_scout_and_display_only_enabled_challenges_with_recipient(self):
        scouts = VendorScouts(LOCATION_NAME_TO_ID)
        name = CHALLENGES[0x3FD]
        lid = LOCATION_NAME_TO_ID[name]
        self.assertEqual(scouts.challenge_request({lid, 0}),
                         {"cmd": "LocationScouts", "locations": [lid], "create_as_hint": 0})
        scouts.update([SimpleNamespace(location=lid, item=1, player=2, flags=1)],
                      lambda item, slot: "Golden Sword", lambda slot: "Other Player")
        memory = Memory()
        menus = MenuRewards(memory)
        address = 0x100000
        memory.write_int32(address, 0x3FD)
        memory.write_int32(address + 4, 0x200000)
        memory.write_bytes(0x200000, b"Win the round.\0")
        menus.tick(address, 17, {name}, set(), scouts)
        self.assertEqual(memory.read_int32(address + 8), 0x3FD)
        self.assertEqual(memory.read_bytes(address + 12, 512).split(b"\0")[0],
                         b"Reward: " + SacColours.PURPLE.wrap("Golden Sword") + b"\n" + SacColours.WHITE.code
                         + b"For Other Player\n\nWin the round.")
        menus.tick(address, 17, {name}, {name}, scouts)
        self.assertTrue(memory.read_bytes(address + 12, 512).startswith(b"Checked:"))
        memory.write_int32(address, 0x3FE)
        menus.tick(address, 17, {name}, set(), scouts)
        self.assertEqual(memory.read_int32(address + 8), 0)

    def test_case_summary_groups_stealth_and_skips_disabled(self):
        case = SACCases.HIGH_ROLLERS_CASINO
        first, second = (stealth_location_name(case, i) for i in (1, 2))
        self.assertEqual(case_summary(case, {first, second}, {first}), b"1/2 checks\nStealth Takedowns 1/2")
        self.assertEqual(case_summary(case, {first}, {first}),
                         b"All checks complete!\nStealth Takedowns " + _count(SacColours.GREEN, "1/1"))
        self.assertEqual(case_summary(case, set(), set()), b"")

    def test_case_summary_colours_only_the_count(self):
        case = SACCases.HIGH_ROLLERS_CASINO
        first, second = (stealth_location_name(case, i) for i in (1, 2))
        allowed = {first, second}
        self.assertEqual(case_summary(case, allowed, set(), {first}, {first}),
                         b"0/2 checks\nStealth Takedowns " + _count(SacColours.BLUE, "0/2"))
        self.assertEqual(case_summary(case, allowed, set(), {first}, set()),
                         b"0/2 checks\nStealth Takedowns " + _count(SacColours.RED, "0/2"))
        self.assertEqual(case_summary(case, allowed, set(), set(), {second}),
                         b"0/2 checks\nStealth Takedowns 0/2")
        self.assertEqual(case_summary(case, allowed, {first}, {first}, {second}),
                         b"1/2 checks\nStealth Takedowns 1/2")
        self.assertEqual(case_summary(case, allowed, allowed, set(), set()),
                         b"All checks complete!\nStealth Takedowns " + _count(SacColours.GREEN, "2/2"))

    def test_colour_codes_do_not_count_toward_line_width(self):
        allowed = {loc.name for loc in CASE_REGIONS[SACCases.HIGH_ROLLERS_CASINO].locations}
        plain = case_summary(SACCases.HIGH_ROLLERS_CASINO, allowed, set())
        coloured = case_summary(SACCases.HIGH_ROLLERS_CASINO, allowed, set(), set(), set())
        stripped = coloured.replace(SacColours.RED.code, b"").replace(SacColours.WHITE.code, b"")
        self.assertEqual(stripped, plain)

    def test_case_detail_shows_one_grouped_summary(self):
        memory = Memory()
        menus = MenuRewards(memory)
        address = 0x100000
        memory.write_int32(address, 5606)
        allowed = set(RATCHET_CHALLENGE_LOCATIONS)
        menus.tick(address, 14, allowed, set(), None)
        text = memory.read_bytes(address + 12, 512).split(b"\0")[0]
        self.assertEqual(text, b"0/5 checks\nChallenges 0/5")
