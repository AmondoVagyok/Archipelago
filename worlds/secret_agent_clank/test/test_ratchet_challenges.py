import struct
import unittest
from pathlib import Path

from ..constants import RATCHET_CHALLENGES_BY_CASE, SACCases
from ..constants.ratchet_challenges import TREEHOUSE_CHALLENGES
from ..core import RuntimeSymbols
from ..core.inventories import RatchetChallengeInventory
from .test_runtime import Memory


class RatchetChallengeTests(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).parents[1] / ".research/ratchet_max_security_wrench.bin"
        if not path.exists():
            path = path.with_name("cells-stall.bin")
        if not path.exists():
            self.skipTest("Local Max-Security capture not present")
        self.pine = Memory()
        self.pine.data[:] = path.read_bytes()
        self.symbols = RuntimeSymbols.parse(self.pine.data[:0x1000000], 0)
        self.reader = RatchetChallengeInventory(self.pine)
        self.assertTrue(self.reader.bind(self.symbols))
        self.base = self.pine.read_int32(self.reader.flags.pointer_address)
        self.pine.data[self.base+0x534:self.base+0x55a] = bytes(0x26)
        self.names = RATCHET_CHALLENGES_BY_CASE[SACCases.MAX_SECURITY_CELLS]

    def test_treehouse_uses_sixth_counter_in_each_arena(self):
        for row, name in enumerate(TREEHOUSE_CHALLENGES.values()):
            self.pine.data[self.base + 0x539 + row * 8] = 1
            self.assertEqual(self.reader.check(), [name])
            self.reader.confirm(name)
        self.assertEqual(self.reader.check(), [])

    def test_max_security_all_five_win_counts(self):
        for i, count in enumerate((1, 2, 4, 128, 255)):
            self.pine.data[self.base+0x534+i] = count
        self.assertEqual(self.reader.check(), list(self.names))

    def test_entry_retry_confirmation_and_rebind(self):
        self.pine.data[self.base+0x534] = 2
        self.reader.sync()
        self.assertEqual(self.reader.check(), [self.names[0]])
        self.assertEqual(self.reader.check(), [self.names[0]])
        self.reader.confirm(self.names[0])
        self.reader.invalidate()
        self.assertEqual(self.reader.check(), [])
        self.assertTrue(self.reader.bind(self.symbols))
        self.reader.sync()
        self.assertEqual(self.reader.check(), [])

    def test_current_save_pointer_and_invalid_pointer(self):
        other = 0x1000000
        self.pine.data[other+0x534:other+0x55a] = bytes(0x26)
        self.pine.data[other+0x535] = 1
        struct.pack_into("<I", self.pine.data, self.reader.flags.pointer_address, other)
        self.assertEqual(self.reader.check(), [self.names[1]])
        struct.pack_into("<I", self.pine.data, self.reader.flags.pointer_address, 0)
        self.assertEqual(self.reader.check(), [])

    def test_changed_signature_and_missing_exports_fail_closed(self):
        address = self.symbols.get("Arena_GetWinCount__FUiUi")
        self.pine.data[address] ^= 1
        self.assertFalse(self.reader.bind(self.symbols))
        self.assertEqual(self.reader.check(), [])
        self.assertFalse(self.reader.bind({}))
        self.assertEqual(self.reader.check(), [])
