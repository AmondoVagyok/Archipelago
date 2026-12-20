from ...constants import SacColours


class VendorTextLayout:
    TITLE_CALLS = (0x3FC, 0x464, 0x4CC)
    DESCRIPTION_CALL = 0x5FC

    @staticmethod
    def _text(value, capacity, colour=None):
        clean = "".join(c if 32 <= ord(c) < 127 or c == "\n" else "?" for c in value)
        prefix = colour.code if colour is not None else b""
        suffix = SacColours.WHITE.code if colour is not None else b""
        content = clean.encode("ascii")[:capacity-len(prefix)-len(suffix)-1]
        return (prefix + content + suffix).ljust(capacity, b"\0")
