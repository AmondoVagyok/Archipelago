"""HUD text box styles: the native font window both the ISO's draw functions and the client fill in."""
import struct
from dataclasses import dataclass

from .text_colours import SacBackgroundColours


@dataclass(frozen=True)
class TextBox:
    """Bounds in the 480 x 272 HUD coordinate system and native packed colour."""
    top: int
    background: int
    left: int = 24
    right: int = 456
    bottom: int = 254
    padding: int = 8

    def window(self) -> bytes:
        if not (0 <= self.left < self.right <= 480 and 0 <= self.top < self.bottom <= 272):
            raise ValueError("Invalid HUD text box bounds")
        if not 0 <= 2 * self.padding < min(self.right - self.left, self.bottom - self.top):
            raise ValueError("Invalid HUD text box padding")
        data = bytearray(0x54)
        struct.pack_into("<4i2h", data, 0, self.left, self.top, self.right, self.bottom, self.padding, self.padding)
        # Native font window: 0x80 selects the supplied fill, 0x40 would hide it.
        struct.pack_into("<I", data, 0x20, 0x87)
        struct.pack_into("<3I", data, 0x28, self.background, 0xFFC0C0C0, 1)
        data[0x39] = 1
        struct.pack_into("<3I", data, 0x3C, 60, 30, 4)
        data[0x48] = 1
        return bytes(data)


SINGLE_LINE = TextBox(top=218, background=SacBackgroundColours.BLUE)
MULTI_LINE = TextBox(top=186, background=SacBackgroundColours.PURPLE)
