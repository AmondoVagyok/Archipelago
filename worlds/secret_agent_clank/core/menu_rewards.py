"""AP text for the selected Case File or challenge, shared by every level."""
from ..constants import (
    RATCHET_CHALLENGES_BY_CASE,
    STEALTH_CASES,
    STEALTH_MAX_PER_CASE,
    SACCases,
    SacColours,
    item_colour,
    stealth_location_name,
)
from ..locations import CASE_REGIONS, LOCATION_NAME_TO_ID, TREEHOUSE_LOCATIONS, SACLocationType
from .batch_io import write_blocks
from .case_menu import CASE_LABELS
from .patches.asm import packed
from .patches.menu_presentation import MenuPresentation

# The renderers request consecutive description IDs for each arena's rows.
_DESCRIPTION_BASES = {
    SACCases.MAX_SECURITY_CELLS: 0x3FD,
    SACCases.THE_MESS_HALL: 0x407,
    SACCases.THE_EXERCISE_YARD: 0x411,
    SACCases.THE_SHOWERS: 0x41B,
    SACCases.PRISON_BREAKOUT: 0x425,
    SACCases.ROOFTOP_DEATHTRAP: 0x11FF,
    SACCases.INSIDE_THE_A_EYE: 0x1205,
    SACCases.BULKHEAD_LOCK: 0x120A,
    SACCases.GLACIARA_SKI_SLOPES: 0x120F,
    SACCases.VENANTONIO_CANALS: 0x1215,
    SACCases.DAMS_EDGE_HYDRANO: 0x121B,
}


def _challenges(case):
    if case in RATCHET_CHALLENGES_BY_CASE:
        return RATCHET_CHALLENGES_BY_CASE[case]
    return tuple(loc.name for loc in CASE_REGIONS[case].locations
                 if loc.type in (SACLocationType.GADGETBOT_CHALLENGE, SACLocationType.SPECIAL_CHALLENGE))


CHALLENGES = {base + index: name for case, base in _DESCRIPTION_BASES.items()
              for index, name in enumerate(_challenges(case))}


T = SACLocationType
_GROUPS = (
    ("Missions", (T.MISSION, T.CASE_COMPLETE)),
    ("Pickups", (T.RATCHET_WEAPON, T.CLANK_WEAPON, T.CLANK_GADGET, T.GADGET_PICKUP)),
    ("Vendors", (T.VENDOR, T.MOD_VENDOR, T.TITAN_VENDOR)),
    ("Titanium Bolts", (T.TITANIUM_BOLT,)),
    ("Skill Points", (T.SKILL_POINT,)),
    ("Alien Codes", (T.ALIEN_CODE,)),
    ("Keycards", (T.KEYCARD,)),
    ("Challenges", (T.GADGETBOT_CHALLENGE, T.SPECIAL_CHALLENGE, T.RATCHET_CHALLENGE, T.TREEHOUSE_CHALLENGE)),
    ("Omni-Key Puzzles", (T.OMNI_KEY,)),
    ("Stealth Takedowns", (T.STEALTH_TAKEDOWN,)),
    ("Cutscenes", (T.CUTSCENE,)),
)
_GROUP_BY_TYPE = {kind: label for label, kinds in _GROUPS for kind in kinds}
_LINE_WIDTH = 68


def _ascii(text):
    return bytes(ord(c) if 32 <= ord(c) < 127 else 63 for c in text)


def _group_colour(group, reachable):
    if group["done"] == group["total"]:
        return SacColours.GREEN
    if reachable is not None and not group["reachable"]:
        return SacColours.RED
    if group["hinted"]:
        return SacColours.BLUE
    return None


def case_summary(case, allowed, checked, hinted=frozenset(), reachable=None):
    """Done/total per location group for the Case File detail window, or b"" if the case has no checks.

    `reachable` is None when logic isn't known, which leaves every unfinished group white or blue.
    """
    definitions = TREEHOUSE_LOCATIONS if case == SACCases.HIGH_TREEHOUSE else CASE_REGIONS[case].locations
    locations = [(loc.name, loc.type) for loc in definitions]
    if case in STEALTH_CASES:
        locations.extend((stealth_location_name(case, n), T.STEALTH_TAKEDOWN)
                         for n in range(1, STEALTH_MAX_PER_CASE + 1))
    groups = {}
    for name, kind in locations:
        if name not in allowed:
            continue
        group = groups.setdefault(_GROUP_BY_TYPE.get(kind, "Other"),
                                  {"done": 0, "total": 0, "hinted": False, "reachable": False})
        group["total"] += 1
        if name in checked:
            group["done"] += 1
        else:
            group["hinted"] |= name in hinted
            group["reachable"] |= reachable is not None and name in reachable
    if not groups:
        return b""
    done = sum(group["done"] for group in groups.values())
    total = sum(group["total"] for group in groups.values())
    lines = [b"All checks complete!" if done == total else f"{done}/{total} checks".encode()]
    row, width = b"", 0
    for label in (*(label for label, _ in _GROUPS), "Other"):
        if label not in groups:
            continue
        group = groups[label]
        count = f"{group['done']}/{group['total']}".encode()
        visible = len(label) + 1 + len(count)
        colour = _group_colour(group, reachable)
        if colour is not None:
            count = colour.wrap(count)
        entry = label.encode() + b" " + count
        if row and width + 2 + visible > _LINE_WIDTH:
            lines.append(row)
            row, width = entry, visible
        elif row:
            row, width = row + b", " + entry, width + 2 + visible
        else:
            row, width = entry, visible
    lines.append(row)
    return b"\n".join(lines)


class MenuRewards:
    def __init__(self, pine):
        self.pine = pine
        self.selection = self.last = None
        self.hinted = frozenset()
        self.reachable = None

    def tick(self, mailbox, screen, allowed, checked, scouts):
        if mailbox is None or not screen or allowed is None:
            self.selection = self.last = None
            return
        selected, pointer, published = self.pine.batch_read_int32([mailbox, mailbox + 4, mailbox + 8])
        selection = (mailbox, screen, selected)
        if selection != self.selection:
            self.selection, self.last = selection, None
        data = b""
        description = False
        if screen == 14 and selected in CASE_LABELS:
            data = case_summary(CASE_LABELS[selected], allowed, checked, self.hinted, self.reachable)
        elif screen != 14 and selected in CHALLENGES and scouts is not None:
            name = CHALLENGES[selected]
            reward = scouts.rewards.get(LOCATION_NAME_TO_ID[name])
            if reward and name in allowed:
                if name in checked:
                    data = SacColours.GREEN.wrap(b"All Rewards Collected!")
                else:
                    data = (b"Reward: " + item_colour(reward.flags).wrap(_ascii(reward.item_name))
                        + b"\n" + SacColours.WHITE.code + b"For " + SacColours.ORANGE.code + _ascii(reward.recipient_name) + SacColours.WHITE.code)
                description = True
        key = (data, pointer)
        if not data:
            if published:
                self.pine.write_int32(mailbox + 8, 0)
            return
        if published == selected and key == self.last:
            return
        capacity = MenuPresentation.CAPACITY
        if description and 0x100000 <= pointer <= 0x2000000 - capacity:
            original, end, _ = self.pine.read_bytes(pointer, capacity).partition(b"\0")
            if end and len(data) + len(original) + 2 < capacity:
                data += b"\n\n" + original
        if self.pine.read_int32(mailbox) != selected:
            return
        # Unpublish first so the game never draws a half-written entry.
        write_blocks(self.pine, [(mailbox + 8, packed([0])), (mailbox + 12, data[:capacity - 1] + b"\0"),
                                 (mailbox + 8, packed([selected]))])
        self.last = key
