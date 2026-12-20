from ...constants import KEYCARD_BITS
from ..global_flags import GlobalFlags
from ..patches import KeycardHunt


class KeycardInventory:
    def __init__(self, pine):
        self.pine = pine
        self.flags = GlobalFlags(pine)
        self.hunt = KeycardHunt(pine)
        self.reported = set()
        self.found = set()
        self.chalice_collected = False

    def bind(self, symbols):
        if (self.hunt.enabled or self.hunt.enable_address is not None) and self.pine.read_int32(0x206328) == 31:
            self.flags.pointer_address = self.hunt.pointer_address
        else:
            self.flags.bind(symbols)

    def sync_from_ap(self, checked):
        self.reported.update(checked)

    def check(self):
        value = self.flags.read(0xAA)
        if value is None:
            return []
        self.found = {name for name, bit in KEYCARD_BITS.items() if value[0] & (1 << bit)}
        chalice = self.flags.read(0xCB)
        self.chalice_collected = chalice is not None and chalice[0] != 0
        return sorted(self.found - self.reported)

    def confirm(self, name: str) -> None:
        """Stop reporting `name`; call only once AP has accepted the check."""
        self.reported.add(name)
