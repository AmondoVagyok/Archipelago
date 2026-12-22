from worlds.sac.constants.deathlink import MISSION_FAILURE
from worlds.sac.iso_patcher.layouts import MissionFailureLayout


class MissionFailure:
    """Read the level's latch even while the game is requesting a restart.

    The failure screen rewrites it every frame. Only the game clears it,
    on reload or when starting another vehicle challenge.
    """

    def __init__(self, pine):
        self.pine = pine
        self.layout: MissionFailureLayout | None = None

    def bind(self, layout: MissionFailureLayout | None) -> None:
        self.layout = layout

    def cause(self) -> str | None:
        layout = self.layout
        if layout is None:
            return None
        token = self.pine.read_int32(layout.flag)
        if token == layout.site.address + 8:
            return MISSION_FAILURE
        if token == layout.site.address + 4:
            return "died"
        return None

    def active(self) -> bool:
        return self.cause() is not None
