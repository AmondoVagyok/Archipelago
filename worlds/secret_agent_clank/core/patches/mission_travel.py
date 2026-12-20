from ...constants import CASE_MODULES, NATIVE_FINISH_CASES, SACCases, NativeFunctions as Functions
from ..address_maps import CURRENT_CASE_ADDRESS
from ..batch_io import read_blocks
from ..symbols import require
from . import mips as m
from .asm import Patch, branch, jump, packed
from .patch import PatchSet


class TravelLayout:
    HELPER_PROLOGUE = (0x27BDFFF0, 0xFFB00000, 0xFFBF0008)
    HELPER_DECISION_OFFSET = 0x14
    HELPER_DECISION = (0x0050102B, 0x14400010, 0x0200202D)
    OPEN_MAP_CALL = 0x20
    MAP_SCREEN_ARGUMENT = 0x34
    MAP_SCREEN_INSTRUCTION = 0x2404000E

    CONTINUE = 0x188
    CONTINUE_END = 0x228
    CONTINUE_END_INSTRUCTION = 0x1240000B
    CALLBACK = 0x38
    CALLBACK_HIGH = 0x158
    CALLBACK_LOW = 0x160
    CALLBACK_TRAVEL_CALL = 0x20
    CALLBACK_RETURN = 0x28
    CALLBACK_EPILOGUE = (0xDFBF0000, 0x03E00008, 0x27BD0010)


class MissionTravel(PatchSet):
    def __init__(self, pine):
        super().__init__(pine)
        self._expected = []
        self.completion_mailbox = None

    def prepare(self, symbols, *, module=None):
        self.patches = []
        self.completion_mailbox = None
        # Klunk owns the transition to the ending and credits.
        if module in (CASE_MODULES[SACCases.KLUNKS_LAIR], 32):
            return self.patches
        helper, map_ender, change, update = require(
            symbols, Functions.UPDATE_CHANGE_TO_LEVEL_OR_MAP_IF_ALREADY_COMPLETED,
            Functions.SCRNGALACTICMAP_SET_LEVEL_ENDER, Functions.UPDATE_CHANGE_TO_LEVEL,
            "SCRNGALACTICMAP_Update__Fv")
        self.patches = [
            *self._prepare_case_files(helper, map_ender, update, change, module),
            *self._prepare_arena_routes(symbols, helper),
            *self._prepare_story_routes(symbols, helper, change),
        ]
        return self.patches

    def _prepare_story_routes(self, symbols, helper, change):
        """Result-screen Continue paths bypass the shared completion helper."""
        edits = []
        highest = symbols.get("GLOBALVARS_GetHighestLevelCanGoTo__Fv")
        for name, offset in (("SCRNGADGETBOTARENA_Update__Fv", 0x124),
                             ("SCRNVEHICLECHALLENGES_Update__Fv", 0x20C)):
            address = symbols.get(name)
            if address is None:
                continue
            if highest is None:
                raise ValueError("Missing story destination export")
            site = address + offset
            self._expect(site, (jump(highest, True), 0, 0x0040202D,
                                jump(change, True), 0x24050001), "Story Continue travel")
            edits.append(Patch(site + 12, packed([jump(change, True)]),
                               packed([jump(helper, True)])))

        vehicle = symbols.get("SCRNVEHICLECHALLENGES_Exit__Fv")
        update = symbols.get("SCRNVEHICLECHALLENGES_Update__Fv")
        if vehicle is not None and update is not None:
            callback = vehicle + 0x90
            self._expect(update + 0x1E4, (0x3C060000 | ((callback + 0x8000) >> 16),
                                         0x0200202D, 0x24C60000 | (callback & 0xFFFF)),
                         "Vehicle movie callback registration")
            if highest is None:
                raise ValueError("Missing story destination export")
            self._expect(callback, (0x27BDFFF0, 0xFFBF0000, jump(highest, True), 0,
                                   0x0040202D, jump(change, True), 0x24050001,
                                   0xDFBF0000, 0x03E00008, 0x27BD0010),
                         "Vehicle movie completion travel")
            edits.append(Patch(callback + 0x14, packed([jump(change, True)]),
                               packed([jump(helper, True)])))

        # The map's level 14 -> 15 movie callback is an explicit player
        # selection. Leave it alone or it will reopen Case Files in a loop.
        self._verify()
        return edits

    def _expect(self, address, instructions, label):
        self._expected.append((address, packed(instructions), label))

    def _verify(self, extra=()):
        expected, self._expected = self._expected, []
        current = read_blocks(self.pine, [*((address, len(data)) for address, data, _ in expected), *extra])
        for (address, data, label), actual in zip(expected, current, strict=False):
            if actual != data:
                raise RuntimeError(f"{label} layout changed at {address:#x}")
        return current[len(expected):]

    def _prepare_case_files(self, helper, map_ender, update, change, module):
        layout = TravelLayout
        self._expect(helper, layout.HELPER_PROLOGUE, "Mission-end travel")
        self._expect(helper + layout.HELPER_DECISION_OFFSET, layout.HELPER_DECISION, "Mission-end travel")
        self._expect(helper + layout.OPEN_MAP_CALL, (jump(map_ender, True),), "Mission-end map")
        self._expect(helper + layout.MAP_SCREEN_ARGUMENT, (layout.MAP_SCREEN_INSTRUCTION,), "Case Files")
        self._expect(update + 0x314, (jump(change, True), 0x24050001), "Case Files travel")

        # Keep the native level-ender flag, pause-mode handling and same-case
        # replay. Fall through to the map even on the first clear.
        edits = [Patch(helper + 0x18, packed([layout.HELPER_DECISION[1]]), packed([m.NOP]))]
        if module in NATIVE_FINISH_CASES:
            # Quasar and Bunker used to rely on seeing the next intro. Use
            # the unreachable direct-travel delay slot as a completion latch.
            mailbox = helper + 0x60
            self._expect(helper + 0x5C, (jump(change, True), 0x24050001), "Completion latch")
            self.completion_mailbox = mailbox
            code = packed([*m.li32(m.T0, mailbox), m.addiu(m.T1, m.ZERO, 1),
                           m.sw(m.T1, 0, m.T0), m.NOP])
            edits = [Patch(helper + 0x0C, self.pine.read_bytes(helper + 0x0C, len(code)), code),
                     Patch(mailbox, packed([0x24050001]), packed([0]))]
            # Both map paths return success. The replacement above never changes s0.
            for offset in (0x44, 0x58):
                self._expect(helper + offset, (0xDFB00000,), "Completion return")
                edits.append(Patch(helper + offset, packed([0xDFB00000]), packed([m.addiu(m.V0, m.ZERO, 1)])))

        # Back in the child list still returns to the parent. At the root,
        # ordinary pause menus keep their previous-screen path. A level end
        # instead passes the *current* module to the map's own travel call.
        # The LUI in the delay slot is relocated with the HUD data.
        hud_high = self.pine.read_int32(update + 0x178)
        if hud_high >> 16 != 0x3C04:
            raise RuntimeError("Case Files HUD address changed")
        for offset, original, replacement in (
            (0xE0, (m.bne(m.V1, m.ZERO, 6),), (m.bne(m.V1, m.ZERO, (0x140 - 0xE4) // 4),)),
            (0x13C, (m.bne(m.V1, m.ZERO, (0x3E0 - 0x140) // 4), hud_high,
                     branch(0x144, 0x1CC), m.NOP),
             (m.beq(m.V1, m.ZERO, (0x1CC - 0x140) // 4), m.lui(m.A0, CURRENT_CASE_ADDRESS >> 16),
              branch(0x144, 0x314), m.lw(m.A0, CURRENT_CASE_ADDRESS & 0xFFFF, m.A0))),
        ):
            self._expect(update + offset, original, "Case Files cancel")
            edits.append(Patch(update + offset, packed(original), packed(replacement)))
        self._verify()
        return edits

    def _prepare_arena_routes(self, symbols, helper):
        update, exit_screen, next_level, set_next, change = require(
            symbols, Functions.SCRNRATCHETARENA_UPDATE, Functions.SCRNRATCHETARENA_EXIT,
            Functions.ARENA_GET_LEVEL_TO_LOAD, Functions.SET_NEXT_LEVEL,
            Functions.UPDATE_CHANGE_TO_LEVEL)
        layout = TravelLayout
        direct = update + layout.CONTINUE
        callback = exit_screen + layout.CALLBACK
        original_direct = (jump(next_level, True), 0, 0x10000014, 0x0040202D)
        checks = (
            (direct, original_direct),
            (update + layout.CONTINUE_END, (layout.CONTINUE_END_INSTRUCTION,)),
            (callback, (0x27BDFFF0, 0xFFBF0000, jump(next_level, True), 0,
                        jump(set_next, True), 0x0040202D)),
            (callback + layout.CALLBACK_TRAVEL_CALL, (jump(change, True),)),
            (callback + layout.CALLBACK_RETURN, layout.CALLBACK_EPILOGUE),
        )
        for address, expected in checks:
            self._expect(address, expected, "Ratchet completion travel")
        self._validate_registered_callback(update, callback)
        self._verify()
        return [
            Patch(direct, packed(original_direct), packed([
                jump(helper, True), 0, branch(direct + 8, update + layout.CONTINUE_END), 0])),
            Patch(callback + layout.CALLBACK_TRAVEL_CALL,
                  packed([jump(change, True)]), packed([jump(helper, True)])),
        ]

    def _validate_registered_callback(self, update, callback):
        """Check the LUI/ADDIU pair points at the movie callback."""
        high = (callback + 0x8000) >> 16
        self._expect(update + TravelLayout.CALLBACK_HIGH,
                     (0x3C060000 | high,), "Ratchet movie callback")
        self._expect(update + TravelLayout.CALLBACK_LOW,
                     (0x24C60000 | (callback & 0xFFFF),), "Ratchet movie callback")
