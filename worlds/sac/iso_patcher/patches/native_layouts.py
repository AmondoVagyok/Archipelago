"""Retail routines several patches read addresses from, or reuse as free space."""
import struct

from worlds.sac.iso_patcher.layouts import HudLayout

from worlds.sac.iso_patcher.toolchain import mips as m
from worlds.sac.iso_patcher.toolchain.image import ModuleImage
from worlds.sac.iso_patcher.toolchain.symbols import require

from .patch_helpers import masked_digest

TRIANGLE = "DEBUGDRAW_DrawTriangle__FPC4VEC3N20UiPC7MATRIX4"
TRIANGLE_SIZE = 352
TRIANGLE_DIGEST = "572b00ad8dd163d5fb2c33d751223e56928bf4186bf2960640ae82a88e1bc37f"


def one_liner(image: ModuleImage, symbols) -> HudLayout:
    show, render = require(symbols, "HUD_ShowOneLiner__FPCcbi", "HUD_RenderOneLiner__Fv")
    pause, palette = require(symbols, "g_PauseModeData", "HUD_gFontColorEntry")
    first, _ = struct.unpack("<2I", image.read(render, 8))
    if image.word(show) != 0x27BDFFE0 or first != 0x27BDFFE0:
        raise RuntimeError("HUD one-liner layout changed")

    def address(base, high, low, high_opcode, low_opcode):
        hi, lo = image.word(base + high), image.word(base + low)
        if hi & 0xFFFF0000 != high_opcode or lo & 0xFFFF0000 != low_opcode:
            raise RuntimeError("Unrecognized native one-liner layout")
        result = m.signed_address(hi, lo)
        if not 0x100000 <= result < 0x2000000 - 256:
            raise RuntimeError("Invalid HUD address")
        return result

    buffer = address(show, 0x30, 0x38, 0x3C040000, 0x24840000)
    timer = address(show, 0x44, 0x4C, 0x3C030000, 0xAC710000)
    cooldown = address(show, 0x1C, 0x20, 0x3C020000, 0x8C430000)
    blink = address(show, 0x2C, 0x34, 0x3C020000, 0xA0450000)
    window = address(render, 0x28, 0x4C, 0x3C040000, 0x24840000)
    left = address(render, 0x68, 0x84, 0x3C030000, 0x8C640000)
    right = address(render, 0xAC, 0xC4, 0x3C030000, 0x8C640000)
    call = image.word(render + 0x98)
    if call >> 26 != 3 or image.word(render + 0xD8) != call:
        raise RuntimeError("HUD one-liner draw call changed")
    draw = (call & 0x03FFFFFF) << 2
    words = struct.unpack("<3I", image.read(draw + 0x6C, 12))
    if words[:2] != (0x3C02FFFF, 0x3442FFFF) or words[2] & 0xFFFF0000 != 0x10A20000 or window - buffer != 256:
        raise RuntimeError("HUD one-liner draw layout changed")
    return HudLayout(buffer=buffer, timer=timer, cooldown=cooldown, blink=blink, window=window,
                     left=left, right=right, screen=pause + 12, palette=palette)


def global_flags_pointer(image: ModuleImage, symbols) -> int:
    """The address of the save pointer GLOBAL_GetFlag reads flags through."""
    address = require(symbols, "GLOBAL_GetFlag__FUiUc")
    w = struct.unpack("<7I", image.read(address, 28))
    if (w[0] & 0xFFFF0000 != 0x3C020000 or w[1] != 0x30A500FF
            or w[2] & 0xFFFF0000 != 0x8C430000
            or w[3:] != (0x00641821, 0x906204E0, 0x03E00008, 0x00451024)):
        raise RuntimeError("Global flag getter layout changed")
    return m.signed_address(w[0], w[2])


def triangle_storage(image: ModuleImage, symbols) -> tuple[int, bytes]:
    """The debug triangle routine only builds vertices on its own stack and never draws them, so its body is free.

    Hash the whole body before using it.
    """
    storage = require(symbols, TRIANGLE)
    original = image.read(storage, TRIANGLE_SIZE)
    words = struct.unpack("<88I", original)
    if masked_digest(original) != TRIANGLE_DIGEST:
        raise RuntimeError("Vendor debug storage layout changed")
    if not (words[14] == words[18] == words[22] and words[49] == words[78]):
        raise RuntimeError("Vendor debug storage calls changed")
    return storage, original
