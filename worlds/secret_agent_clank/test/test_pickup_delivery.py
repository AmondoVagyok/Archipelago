import unittest

from ..constants.weapon_order import WeaponSlot
from ..core.patches import mips as m
from ..core.patches.weapon_pickup import WeaponPickup
from .mips_cpu import CPU
from .test_runtime import Memory


class PickupDeliveryTests(unittest.TestCase):
    def test_casino_trigger(self):
        wait, getter, flag, table, entry = range(0x100000, 0x150000, 0x10000)
        p = Memory()
        p.write_int8 = lambda address, value: p.batch_write_int8([(address, value)])
        p.write_bytes(entry, WeaponPickup.casino_delivery(wait, getter, flag, table))
        for slot, owned in ((WeaponSlot.HOLOMONOCLE, False), (WeaponSlot.CUFFLINK, True),
                            (WeaponSlot.HOLOMONOCLE, True)):
            with self.subTest(slot=slot, owned=owned):
                cpu = CPU(p)
                cpu.r[m.S3], cpu.r[m.S2] = 0x200000, 0x210000
                p.write_int32(cpu.r[m.S3], slot)
                p.write_int8(table + slot, 1)

                def has_gadget(state):
                    self.assertEqual(state.r[m.A0], WeaponSlot.HOLOMONOCLE)
                    state.r[m.V0] = int(owned)

                def get_flag(state):
                    self.assertEqual(state.r[m.A0:m.A2], [0xC6, 0])

                skip = owned and slot == WeaponSlot.HOLOMONOCLE
                cpu.run(entry, wait + (0x60 if skip else 0xD0), {getter: has_gadget, flag: get_flag})
                self.assertEqual(p.read_int8(table + slot), 2 if skip else 1)
                self.assertEqual(flag in cpu.calls, not skip)
                if skip:
                    self.assertEqual(cpu.r[m.A0], cpu.r[m.S2])
