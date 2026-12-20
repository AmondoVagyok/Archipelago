from enum import IntEnum

COLOUR_ESCAPE = 0x90


class SacColours(IntEnum):
    """IDs for the game's 0x90 text colour escape, from HUD_gFontColorEntry. The game rewrites
    IDs 1-8 for each screen, so only the fixed entries 9-16 are listed."""

    RED = 0x09
    BLUE = 0x0A
    GREEN = 0x0B
    ORANGE = 0x0C
    PURPLE = 0x0D
    BROWN = 0x0E
    WHITE = 0x0F
    YELLOW = 0x10

    @property
    def code(self) -> bytes:
        return bytes((COLOUR_ESCAPE, self))

    def wrap(self, text: str | bytes) -> bytes:
        """`text` in this colour, then back to white."""
        body = text.encode("ascii") if isinstance(text, str) else text
        return self.code + body + SacColours.WHITE.code
