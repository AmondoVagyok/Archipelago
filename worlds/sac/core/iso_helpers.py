"""RAM controls for a verified, rebased level. Create a fresh instance per load.

    iso = IsoHelpers(pine, module, layout)
    shown = iso.draw_multiline_textbox("Received gadget\nfrom Niall", 240, SacBackgroundColours.BLUE, 8)

Pass the worker's TickBatch as `pine`: writes go out with the tick's flush, and each
method reads the game state and what it needs in one request. Times are game frames.
Retry a False result later. The vendor and native one-liner share the text buffer,
so never publish while a menu is open.
"""
import struct
from dataclasses import replace

from worlds.sac.constants import MULTI_LINE, SINGLE_LINE, GameState, SacBackgroundColours, SacColours
from worlds.sac.constants.text_colours import COLOUR_ESCAPE
from worlds.sac.iso_patcher.layouts import LevelLayout

GAME_STATE = ((4, GameState.CURRENT_MODULE), (4, GameState.REQUESTED_MODULE), (4, GameState.STATE))


class IsoHelpers:
    def __init__(self, pine, module: int, layout: LevelLayout):
        self.pine = pine
        self.module = module
        self.layout = layout

    def _read(self, reads=()):
        """The values at `reads`, or None unless this module is loaded and in gameplay."""
        current, pending, state, *values = self.pine.batch_read([*GAME_STATE, *reads])
        if (current, pending, state) != (self.module, GameState.NO_PENDING_LOAD, GameState.GAMEPLAY):
            return None
        return values

    def renew_heartbeat(self, frames=180) -> bool:
        if self._read() is None:
            return False
        self.pine.write_int32(self.layout.connection_warning.heartbeat, frames)
        return True

    def checked_locations(self) -> set[str]:
        """Read the pickup and vendor flags recorded by the ISO hooks."""
        hooks = self.layout.hooks
        entries = [(hooks.tables[kind] + slot, name) for kind, slots in hooks.locations.items()
                   for slot, name in slots.items()]
        flags = self._read([(1, address) for address, _ in entries]) if entries else None
        if flags is None:
            return set()
        return {name for (_, name), flag in zip(entries, flags, strict=True) if flag == 2}

    def draw_singleline_textbox(self, text, time=20, background=SacBackgroundColours.BLUE, padding=8, **bounds):
        return self._draw(SINGLE_LINE, text, time, background, padding, bounds)

    def draw_multiline_textbox(self, text, time=20, background=SacBackgroundColours.PURPLE, padding=8, **bounds):
        return self._draw(MULTI_LINE, text, time, background, padding, bounds)

    def _draw(self, style, text, time, background, padding, bounds):
        """Bounds override left, top, right and bottom in 480 x 272 HUD coordinates."""
        hud = self.layout.hud
        if hud is None:
            raise RuntimeError("Rebuild the ISO and runtime layout to export HUD addresses")
        if type(time) is not int or not 1 <= time <= 0x7FFFFFFF:
            raise ValueError("Expected a positive frame count")
        raw = text.encode("ascii") if isinstance(text, str) else bytes(text)
        raw = raw.removesuffix(b"\0")
        if not 1 <= len(raw) <= 255 or b"\0" in raw:
            raise ValueError("Expected 1 to 255 bytes of HUD text without embedded NULs")
        if isinstance(background, bytes):
            if len(background) != 2 or background[0] != COLOUR_ESCAPE:
                raise ValueError("Expected a SacColours escape code")
            background = SacColours(background[1])
        reads = [(4, hud.screen), (4, hud.timer), (4, hud.cooldown)]
        if isinstance(background, SacColours):
            # Text escape IDs are one-based. The palette contains packed RGBA words.
            reads.append((4, hud.palette + 4 * (int(background) - 1)))
        values = self._read(reads)
        if values is None or any(values[:3]):
            return False
        if isinstance(background, SacColours):
            background = values[3]
        window = bytearray(replace(style, background=background, padding=padding, **bounds).window())
        struct.pack_into("<I", window, 0x14, hud.buffer)
        # Disable the native end caps and publish the timer last; the tick flushes it all as one request.
        writes = []
        for address, data in ((hud.buffer, raw.ljust(256, b"\0")), (hud.window, window)):
            writes.extend((4, address + i, bytes(data[i:i + 4])) for i in range(0, len(data), 4))
        writes.extend([(4, hud.left, b"\xff" * 4), (4, hud.right, b"\xff" * 4),
                       (1, hud.blink, b"\0"), (4, hud.timer, struct.pack("<I", time))])
        self.pine.batch_write(writes)
        return True
