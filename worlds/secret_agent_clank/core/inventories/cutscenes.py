
from ...constants import CUTSCENE_FLAGS
from ...pypine import Pine
from .case_events import EventFlagInventory


class CutsceneInventory(EventFlagInventory):

    def __init__(self, pine: Pine) -> None:
        super().__init__(pine, CUTSCENE_FLAGS)
