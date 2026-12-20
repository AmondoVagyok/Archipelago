import unittest

from test.general import setup_multiworld

from ..constants import SACClankGadgets
from ..constants.weapon_order import WeaponSlot
from ..core.patches import mips as m
from ..core.patches.asm import MARKER, jump, packed
from ..core.patches.hooks import LocationHooks
from ..core.patches.level_build import FileMemory
from ..core.patches.module_arena import ModuleArena
from ..core.patches.omni_key import prepare_omni_key
from ..locations import OMNI_KEY_BY_MODULE
from ..options import OmniKey
from ..world import SecretAgentClankWorld
from .mips_cpu import CPU
from .test_runtime import Memory


class OmniKeyTests(unittest.TestCase):
    def test_choice_and_reachability(self):
        self.assertEqual(set(OMNI_KEY_BY_MODULE), {4, 11, 13, 16, 19, 22, 29})
        for choice, mode in ((None, 0), ("location", 1), ("skip", 2)):
            with self.subTest(choice=choice):
                mw = setup_multiworld(SecretAgentClankWorld, seed=12345,
                                      options={"omni_key": choice} if choice else {})
                world = mw.worlds[1]
                self.assertEqual(world.fill_slot_data()["omni_key"], mode)
                locks = [loc for loc in mw.get_locations(1) if loc.name in OMNI_KEY_BY_MODULE.values()]
                self.assertEqual(len(locks), 7 if mode == OmniKey.option_location else 0)
                self.assertEqual(len(mw.itempool), len(mw.get_unfilled_locations(1)))
                if locks:
                    state = mw.get_all_state(False)
                    self.assertTrue(all(loc.can_reach(state) for loc in locks))
                    while state.has(SACClankGadgets.OMNIKEY, 1):
                        state.remove(world.create_item(SACClankGadgets.OMNIKEY))
                    self.assertFalse(any(loc.can_reach(state) for loc in locks))

    def test_lock_interaction_and_success(self):
        base, change, update, start, color, getter = range(0x100000, 0x106000, 0x1000)
        symbols = dict(zip(("OmniKeyLock_ChangeState__FP4MobyUi", "OmniKeyLock_Update__FP4Mobyf",
                            "OmniKeyController_StartMinigame__FP4Moby", "OmniKeyLock_UpdateLockColor__FP4Moby",
                            "GADGET_PlayerHasGadget__FUi"), (change, update, start, color, getter), strict=True))
        p = Memory()
        p.write_int8 = lambda addr, value: p.batch_write_int8([(addr, value)])
        p.write_bytes(update + 0x5C, packed([jump(getter, True), m.addiu(m.A0, m.ZERO, WeaponSlot.OMNIKEY)]))
        p.write_bytes(change + 0x164, packed([jump(start, True), m.lw(m.A0, 0, m.A1)]))
        p.write_bytes(update + 0x290, packed([jump(color, True), m.sb(m.V0, 12, m.S2)]))
        hooks = LocationHooks(p)
        hooks.module, hooks.installed = 4, True
        hooks.marker_address, hooks.entitlement_table = base, base + 64
        p.write_bytes(base, MARKER)
        p.write_int32(0x206328, 4)
        loaded = p.read_bytes(base, 0x8000)
        arena = ModuleArena(base, loaded, 0x6000)
        patches = prepare_omni_key(FileMemory(base, loaded, 4), symbols, 4, arena, hooks)
        for patch in patches + arena.patches:
            p.write_bytes(patch.address, patch.replacement)
        controller = 0x150000
        p.write_int32(base + 128, controller)
        for mode in (0, 1, 2):
            for owned in (False, True):
                with self.subTest(mode=mode, owned=owned):
                    hooks.reported.clear()
                    hooks.omni_mode = mode
                    p.write_int32(hooks.omni_address, mode)
                    p.write_int8(hooks.entitlement_table + WeaponSlot.OMNIKEY, 1 + owned)
                    p.write_int8(controller + 0x45, 0)
                    cpu = CPU(p)
                    cpu.r[m.A1] = base + 128
                    cpu.run(change + 0x164, change + 0x16C, (start,))
                    skip = mode == OmniKey.option_skip and owned
                    self.assertEqual(cpu.calls, [] if skip else [start])
                    self.assertEqual(p.read_int8(controller + 0x45), 2 if skip else 0)
                    self.assertEqual(hooks.poll(), [])
                    cpu.r[m.S2], cpu.r[m.V0] = base + 256, 1
                    cpu.run(update + 0x290, update + 0x298, (color,))
                    self.assertEqual(cpu.calls[-1], color)
                    self.assertEqual(p.read_int8(base + 268), 1)
                    self.assertEqual(hooks.poll(), [OMNI_KEY_BY_MODULE[4]] if mode == 1 else [])
                    self.assertEqual(hooks.poll(), [])
