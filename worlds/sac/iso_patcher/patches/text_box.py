"""Build a callable HUD draw function for a patch.

    draw = build_text_box(plan, MULTI_LINE, left=32, background=SacBackgroundColours.PURPLE)
    asm.emit(*m.li32(m.A0, text_address), jump(draw, True), m.NOP)

Pass a NUL-terminated game string in a0 (LF for line breaks). Call once per
visible frame from a HUD hook, saving ra as for any native call. The caller
owns the text and timing. Each function has its own writable window.
"""
from dataclasses import replace

from worlds.sac.constants import SINGLE_LINE, TextBox
from worlds.sac.constants.text_box import EFFECT_TAG, EFFECT_TAG_OFFSET, OPENING_OFFSETS
from worlds.sac.iso_patcher.layouts import HudLayout
from worlds.sac.iso_patcher.toolchain import mips as m
from worlds.sac.iso_patcher.toolchain.asm import jump, packed
from worlds.sac.iso_patcher.toolchain.symbols import require

from .level_plan import LevelPlan


def build_text_box(plan: LevelPlan, style: TextBox = SINGLE_LINE, **overrides) -> int:
    """Return a MIPS entry point taking the text pointer in a0."""
    draw = require(plan.symbols, "HUD_FontPrintWindowArea__FP20tFontPrintWindowData")
    window = plan.arena.allocate(replace(style, **overrides).window())
    # Tail-call the native renderer so it returns directly to our caller.
    return plan.arena.allocate(packed([
        *m.li32(m.T0, window), m.sw(m.A0, 0x14, m.T0),
        jump(draw), m.addu(m.A0, m.T0, m.ZERO),
    ]))


def build_hud_effects(plan: LevelPlan, hud: HudLayout) -> HudLayout:
    """Intercept the window and both cap draws, leaving ordinary retail calls alone.

    RAM words are remaining opening frames, vertical cap scale (float), final
    top and bottom. Only the window draw advances the animation, once per frame.
    """
    render, draw = require(plan.symbols, "HUD_RenderOneLiner__Fv",
                           "HUD_FontPrintWindowArea__FP20tFontPrintWindowData")
    image = plan.image
    if image.word(render + 0x48) != jump(draw, True):
        raise RuntimeError("Unexpected one-liner window call")
    cap = image.word(render + 0x98)
    if cap >> 26 != 3 or image.word(render + 0xD8) != cap or image.word(render + 0x64) != m.dmove(m.A0, m.S1):
        raise RuntimeError("Unexpected one-liner border calls")

    state = plan.arena.allocate(bytes(16) + OPENING_OFFSETS)
    # Countdown is armed by the client when it publishes a new window.
    asm = m.Assembler(*m.li32(m.T1, state), m.lw(m.T2, 0, m.T1))
    asm.branch(m.beq(m.T2, m.ZERO, 0), "draw")
    asm.emit(m.lbu(m.T3, EFFECT_TAG_OFFSET, m.A0), m.xori(m.T3, m.T3, EFFECT_TAG))
    asm.branch(m.bne(m.T3, m.ZERO, 0), "draw", delay=m.sw(m.ZERO, 0, m.T1))
    asm.emit(m.addiu(m.T2, m.T2, -1), m.sw(m.T2, 0, m.T1),
             m.andi(m.T2, m.T2, 7), m.addu(m.T2, m.T1, m.T2),
             m.lbu(m.T3, 16, m.T2), m.lw(m.T4, 8, m.T1), m.lw(m.T5, 12, m.T1),
             m.addu(m.T4, m.T4, m.T3), m.addu(m.T5, m.T5, m.T3),
             m.sw(m.T4, 4, m.A0), m.sw(m.T5, 12, m.A0))
    asm.label("draw")
    asm.emit(jump(draw), m.NOP)
    window = plan.arena.allocate(asm.code())

    # s1 is the active window. Preserve f12 (width), replace only f13 (height).
    asm = m.Assembler(m.lbu(m.T1, EFFECT_TAG_OFFSET, m.S1), m.xori(m.T1, m.T1, EFFECT_TAG))
    asm.branch(m.bne(m.T1, m.ZERO, 0), "native")
    asm.emit(*m.li32(m.T1, state), m.lw(m.T2, 4, m.T1))
    asm.branch(m.beq(m.T2, m.ZERO, 0), "native")
    asm.emit(0x448A6800)  # mtc1 t2, f13
    asm.label("native")
    asm.emit(jump((cap & 0x03FFFFFF) << 2), m.NOP)
    border = plan.arena.allocate(asm.code())
    plan.patches.extend(plan.capture([
        (render + offset, packed([jump(target, True)]))
        for offset, target in ((0x48, window), (0x98, border), (0xD8, border))
    ]))
    return replace(hud, opening=state)
