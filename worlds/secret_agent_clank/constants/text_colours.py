from enum import IntEnum

COLOUR_ESCAPE = 0x90

# NetworkItem.flags bits.
PROGRESSION_FLAG = 0b001
USEFUL_FLAG = 0b010
TRAP_FLAG = 0b100


class SacColours(IntEnum):
    """IDs for the game's 0x90 text colour escape, from HUD_gFontColorEntry. The game rewrites
    IDs 1-8 for each screen, so only the fixed entries 9-16 are listed."""

    RED = 0x09
    BLUE = 0x0A
    GREEN = 0x0B
    ORANGE = 0x0C
    LIGHT_PURPLE = 0x05
    TEAL = 0x06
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


def item_colour(flags: int) -> SacColours:
    """Colour for an item name by its classification flags."""
    if flags & TRAP_FLAG:
        return SacColours.RED
    if flags & PROGRESSION_FLAG:
        return SacColours.LIGHT_PURPLE
    if flags & USEFUL_FLAG:
        return SacColours.TEAL
    return SacColours.GREEN
