"""Build a callable HUD draw function for a patch.

    draw = build_text_box(plan, MULTI_LINE, left=32, background=SacBackgroundColours.PURPLE)
    asm.emit(*m.li32(m.A0, text_address), jump(draw, True), m.NOP)

Pass a NUL-terminated game string in a0 (LF for line breaks). Call once per
visible frame from a HUD hook, saving ra as for any native call. The caller
owns the text and timing. Each function has its own writable window.
"""
from dataclasses import replace

from worlds.sac.constants import SINGLE_LINE, TextBox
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
