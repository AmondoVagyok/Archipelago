import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from worlds.sac.constants import (
    ARENA_FLAG_BASES,
    RATCHET_CHALLENGE_FLAGS,
    RATCHET_CHALLENGES_BY_CASE,
    TREEHOUSE_CHALLENGES,
    PauseScreen,
    Player,
    ResidentLoader,
    VendorRow,
)
from worlds.sac.constants.deathlink import CLANK_DEATHS, DeathCause
from worlds.sac.core.inventories.vendor import VendorState
from worlds.sac.core.patches.identity import WrongPatchedGame
from worlds.sac.core.player import ActivePlayer
from worlds.sac.core.runtime import Runtime
from worlds.sac.iso_patcher.layouts import Address, DeathStatesLayout


class Memory:
    def __init__(self, size=0x200000):
        self.data = bytearray(size)

    def read_int32(self, address):
        return int.from_bytes(self.data[address:address + 4], "little")

    def write_int32(self, address, value):
        self.data[address:address + 4] = struct.pack("<I", value)

    def read_bytes(self, address, size):
        return bytes(self.data[address:address + size])

    def batch_read_int32(self, addresses):
        return [self.read_int32(address) for address in addresses]


def native(**fields):
    defaults = {"player_pointer": Address(0x100), "death_states": None, "pause_screen": Address(0x200),
                "vendor_header": Address(0x300)}
    return SimpleNamespace(**{**defaults, **fields})


class ArenaFlagTests(unittest.TestCase):
    def test_each_case_runs_prison_then_treehouse(self):
        for case, base in ARENA_FLAG_BASES.items():
            names = (*RATCHET_CHALLENGES_BY_CASE[case], TREEHOUSE_CHALLENGES[case])
            self.assertEqual([RATCHET_CHALLENGE_FLAGS[name].index for name in names], list(range(base, base + 6)))
        self.assertEqual(len({flag.index for flag in RATCHET_CHALLENGE_FLAGS.values()}), 30)


class ActivePlayerTests(unittest.TestCase):
    def setUp(self):
        self.memory = Memory()
        self.player = ActivePlayer(self.memory)
        self.memory.write_int32(0x100, 0x101000)

    def test_clank_death_vtable_names_cause(self):
        deaths = {name: Address(0x104000 + 16 * i) for i, name in enumerate(CLANK_DEATHS)}
        states = frozenset({*deaths.values(), Address(0x105000)})
        layout = DeathStatesLayout(kind="Clank", offset=Player.CLANK_STATE, deaths=deaths, states=states)
        self.player.bind(native(death_states=layout))
        self.memory.write_int32(0x101000 + Player.CLANK_STATE, 0x102000)
        self.memory.write_int32(0x102008, deaths["_vt$11MissionFail"])
        self.assertEqual(self.player.death_state_sample(), (0x101000, DeathCause.MISSION_FAILURE))
        self.memory.write_int32(0x102008, 0x105000)
        self.assertEqual(self.player.death_state_sample(), (0x101000, None))
        self.memory.write_int32(0x102008, 0x106000)
        self.assertIsNone(self.player.death_state_sample())

    def test_operatives_without_death_states(self):
        layout = DeathStatesLayout(kind="Ratchet", offset=Player.RATCHET_STATE, deaths={}, states=frozenset())
        self.player.bind(native(death_states=layout), detect_deaths=False)
        self.assertIsNone(self.player.state_offset)
        self.assertIsNone(self.player.death_state_sample())
        self.player.bind(None)
        self.assertIsNone(self.player.current_player())


class VendorStateTests(unittest.TestCase):
    def setUp(self):
        self.memory = Memory()
        self.vendor = VendorState(self.memory)

    def open(self, rows):
        self.memory.write_int32(0x200, PauseScreen.VENDORS[0])
        self.memory.data[0x300:0x310] = struct.pack("<4I", 0x101000, len(rows), 1, 0)
        for i, (icon, weapon) in enumerate(rows):
            row = 0x101000 + i * VendorRow.STRIDE
            self.memory.write_int32(row + VendorRow.ACTIVE, 1)
            self.memory.write_int32(row + VendorRow.ICON, icon)
            self.memory.write_int32(row + VendorRow.WEAPON_ID, weapon)

    def test_reads_rows_only_where_ap_runs_the_shop(self):
        self.open([(5, 12), (6, 13)])
        self.vendor.bind(native(), enabled=False)
        self.assertFalse(self.vendor.active)
        self.assertEqual(self.vendor.read_items(), [])
        self.vendor.bind(native(), enabled=True)
        self.assertTrue(self.vendor.active)
        self.assertEqual([(row.icon, row.weapon_id) for row in self.vendor.read_items()], [(5, 12), (6, 13)])

    def test_rejects_an_implausible_header(self):
        self.open([(5, 12)])
        self.memory.data[0x300:0x310] = struct.pack("<4I", 0x101001, 1, 1, 0)
        self.vendor.bind(native(), enabled=True)
        self.assertIsNone(self.vendor.header())


class RuntimeVerifyTests(unittest.TestCase):
    def setUp(self):
        self.memory = Memory(0x2000000)
        level = SimpleNamespace(size=0x1000, identity=b"SACISO1\0id", identity_address=Address(0x200))
        frontend = SimpleNamespace(size=0x1000, identity=b"front", identity_address=Address(0x200),
                                   config_address=Address(0x300))
        build = SimpleNamespace(build_id="test", elf_crc="0", loader_routine=0x100000,
                                frontend=frontend, levels={4: level})
        self.runtime = Runtime(self.memory, build)
        self.runtime.guard = Mock()

    def load(self, module, base, identity):
        for address, value in zip((ResidentLoader.STATE, ResidentLoader.STATUS, ResidentLoader.TARGET,
                                   ResidentLoader.HANDLE), (5, 1, module, base), strict=True):
            self.memory.write_int32(address, value)
        self.memory.data[base + 0x200:base + 0x200 + len(identity)] = identity

    def test_loaded_level(self):
        self.load(4, 0x800000, b"SACISO1\0id")
        self.assertEqual(self.runtime.verify(), (4, 0x800000))

    def test_mid_load(self):
        self.load(4, 0x800000, b"SACISO1\0id")
        self.memory.write_int32(ResidentLoader.STATUS, 0)
        self.assertIsNone(self.runtime.verify())

    def test_other_build_refused(self):
        self.load(4, 0x800000, b"SACISO1\0xx")
        with self.assertRaises(WrongPatchedGame):
            self.runtime.verify()
        self.load(9, 0x800000, b"SACISO1\0id")
        with self.assertRaises(WrongPatchedGame):
            self.runtime.verify()


if __name__ == "__main__":
    unittest.main()
