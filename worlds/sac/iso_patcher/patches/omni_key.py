"""Omni-Key locks. Skip mode opens a lock on interaction when Clank owns the key.
Location mode records a check when a puzzle is solved. Both reuse the lock's own
success path, so doors open as normal.
"""
from worlds.sac.constants import OMNI_KEY_MODULES, WeaponSlot
from worlds.sac.constants.options import OmnikeyOptions
from worlds.sac.iso_patcher.toolchain import mips as m
from worlds.sac.iso_patcher.toolchain.asm import Patch, check, jump, packed
from worlds.sac.iso_patcher.toolchain.symbols import require

from .level_plan import LevelPlan


def start_lock(mode, entitlement, start):
    # Skip mode: give the lock the win result (2) directly instead of starting
    # the minigame, which would pause the music and change the controls.
    return packed([
        *m.li32(m.T0, mode), m.lbu(m.T1, 0, m.T0),
        m.addiu(m.T2, m.ZERO, OmnikeyOptions.SKIP),
        m.bne(m.T1, m.T2, 8), 0,
        *m.li32(m.T0, entitlement), m.lbu(m.T1, WeaponSlot.OMNIKEY, m.T0),
        m.bne(m.T1, m.T2, 3), 0,
        m.jr(m.RA), m.sb(m.T2, 0x45, m.A0),
        jump(start), 0,
    ])


def build_omni_key(plan: LevelPlan) -> None:
    if plan.module not in OMNI_KEY_MODULES:
        return
    memory, symbols, arena = plan.image, plan.symbols, plan.arena
    change, update, start, color, getter = require(
        symbols, "OmniKeyLock_ChangeState__FP4MobyUi", "OmniKeyLock_Update__FP4Mobyf",
        "OmniKeyController_StartMinigame__FP4Moby", "OmniKeyLock_UpdateLockColor__FP4Moby",
        "GADGET_PlayerHasGadget__FUi")
    check(memory.read(update + 0x5C, 8) == packed([
        jump(getter, True), m.addiu(m.A0, m.ZERO, WeaponSlot.OMNIKEY)
    ]), "Omni-Key ownership gate changed")
    mode = plan.omni_address = arena.allocate(bytes(4))
    entry = arena.allocate(start_lock(mode, plan.entitlement_table, start))
    # Hook only the success path, so cancelled or failed attempts never count.
    solved = arena.allocate(packed([
        *m.li32(m.T0, mode), m.lbu(m.T1, 0, m.T0),
        m.addiu(m.T2, m.ZERO, OmnikeyOptions.LOCATION),
        m.bne(m.T1, m.T2, 2), 0, m.sb(m.T2, 1, m.T0),
        jump(color), 0,
    ]))
    for site, target, delay, wrapper in (
        (change + 0x164, start, m.lw(m.A0, 0, m.A1), entry),
        (update + 0x290, color, m.sb(m.V0, 0xC, m.S2), solved),
    ):
        original = packed([jump(target, True), delay])
        check(memory.read(site, 8) == original, "Omni-Key interaction changed")
        plan.patches.append(Patch(site, original[:4], packed([jump(wrapper, True)])))
