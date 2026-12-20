import unittest
from pathlib import Path
from unittest.mock import Mock

from ..constants import (
    CASE_NAME_TO_CASE,
    CHAPTER_ENTRIES,
    CUTSCENE_FLAGS,
    MISSION_COMPLETE_NAME,
    SACCases,
    SACCutsceneLocations,
)
from ..core import Core, RuntimeSymbols
from ..core.patches import MissionTravel
from .mips_cpu import CPU
from .test_runtime import TEST_BUILD, Memory


class QuasarCompletionTests(unittest.TestCase):
    CASE_NAME = SACCases.THE_QUASAR_FIELDS
    MODULE = 24
    NEXT_INTRO = SACCutsceneLocations.PRISON_BREAKOUT_ENTER_CUTSCENE

    def test_next_intro_does_not_report_previous_case_completion(self):
        for all_missions in (False, True):
            with self.subTest(all_missions=all_missions):
                p = Memory()
                core = Core(p, permanent_build=TEST_BUILD)
                case = CASE_NAME_TO_CASE[self.CASE_NAME]
                entry = CHAPTER_ENTRIES[case.name][0]
                inv = core.missions
                inv._resolved_cases = {case.name: [0x12000C]}
                inv._resolved_title_ids = {case.name: [entry.title_id]}
                inv._story_addresses = {case.name: [0x12000C]}
                intro = self.NEXT_INTRO
                flag = CUTSCENE_FLAGS[intro]
                p.data[flag.address] = flag.mask
                p.write_int32(0x12000C, 3)
                p.writes.clear()
                self.assertIn(intro, core.cutscenes.check())
                self.assertEqual(inv.check_all(all_missions=all_missions), [])
                self.assertFalse(inv.completed[entry.name])
                self.assertEqual(p.writes, [])

    def test_finish_is_captured_once_without_forcing_a_reload(self):
        for all_missions in (False, True):
            with self.subTest(all_missions=all_missions):
                p = Memory()
                core = Core(p, permanent_build=TEST_BUILD)
                core.missions_all = lambda: all_missions
                sent = []
                core.send_location = lambda name: sent.append(name) or True
                runtime = core.native_runtime
                runtime.bound = (self.MODULE, 0x328B00)
                runtime.verify = Mock(return_value=runtime.bound)
                runtime._sync_configuration = Mock()
                runtime.startup_barrier = Mock(attached=True, STATE=0x100)
                runtime.startup_barrier.held_module.return_value = None
                runtime.hooks = Mock(installed=True, module=self.MODULE, entitlement_table=None)
                runtime.mission_travel = Mock(completion_mailbox=0x110000)
                runtime.connection_warning = Mock()
                p.batch_write_int32([(0x206328, self.MODULE), (0x206324, 0xFFFFFFFF),
                                     (0x206338, 3), (0x100, 5), (0x110000, 1)])
                case = CASE_NAME_TO_CASE[self.CASE_NAME]
                entry = CHAPTER_ENTRIES[case.name][0]
                expected = entry.name if all_missions else MISSION_COMPLETE_NAME[case.name]
                self.assertTrue(runtime.service(set(), {}))
                self.assertEqual(p.read_int32(0x110000), 0)
                self.assertTrue(runtime.service(set(), {}))
                self.assertEqual(sent, [expected])
                self.assertEqual(p.read_int32(0x206324), 0xFFFFFFFF)
                inv = core.missions
                inv._resolved_cases = {case.name: [0x12000C]}
                inv._resolved_title_ids = {case.name: [entry.title_id]}
                p.data[0x12000C] = 2
                self.assertEqual(inv.check(case, all_missions=all_missions), [])
                self.assertEqual(p.read_int32(0x12000C), 3)
                self.assertEqual(p.read_int8(CUTSCENE_FLAGS[self.NEXT_INTRO].address), 0)

    def test_server_check_restores_completion_on_reconnect(self):
        p = Memory()
        inv = Core(p, permanent_build=TEST_BUILD).missions
        case = CASE_NAME_TO_CASE[self.CASE_NAME]
        entry = CHAPTER_ENTRIES[case.name][0]
        inv._resolved_cases = {case.name: [0x12000C]}
        inv._resolved_title_ids = {case.name: [entry.title_id]}
        inv.sync_from_ap({MISSION_COMPLETE_NAME[case.name]})
        inv.check(case, all_missions=False)
        self.assertEqual(p.read_int32(0x12000C), 3)
        self.assertEqual(p.read_int8(CUTSCENE_FLAGS[self.NEXT_INTRO].address), 0)

    def test_hook_records_finish_without_requesting_travel(self):
        capture = Path(__file__).parents[1] / ".research/SAC.p2s.ram"
        if not capture.exists():
            self.skipTest("Local clean capture unavailable")
        p = Memory()
        p.data[:] = capture.read_bytes()
        symbols = RuntimeSymbols.parse(p.data[:0x1000000], 0)
        travel = MissionTravel(p)
        changes = travel.prepare(symbols, module=self.MODULE)
        for change in changes:
            p.data[change.address:change.address + len(change.replacement)] = change.replacement
        helper = symbols["UPDATE_ChangeToLevelOrMapIfAlreadyCompleted__Fi"]
        ender = symbols["SCRNGALACTICMAP_SetLevelEnder__Fv"]
        mode = symbols["UPDATE_IsGameInThisMode__F14GAME_MODE_LIST"]
        for paused, target in enumerate(("PAUSEMODE_SetPauseMode__FUibT1",
                                         "PAUSEMODE_RequestScreenWithNoPreviousScreenTracking__FUi")):
            p.write_int32(travel.completion_mailbox, 0)
            cpu = CPU(p)
            cpu.run(helper, stubs={
                ender: lambda c: self.assertEqual(p.read_int32(travel.completion_mailbox), 1),
                mode: lambda c: c.r.__setitem__(2, paused),
                symbols[target]: lambda c: self.assertEqual(c.r[4], 14),
            })
            self.assertEqual(cpu.calls, [ender, mode, symbols[target]])
            self.assertEqual(cpu.r[2], 1)

    def test_rejected_check_is_retained_for_retry(self):
        core = Core(Memory(), permanent_build=TEST_BUILD)
        core.send_location = Mock(return_value=False)
        core.missions_all = lambda: True
        core._record_mission_completion(self.CASE_NAME)
        case = CASE_NAME_TO_CASE[self.CASE_NAME]
        core.missions._resolved_cases = {}
        self.assertEqual(core.missions.check_all(all_missions=True), [CHAPTER_ENTRIES[case.name][0].name])


class UnderwaterCompletionTests(QuasarCompletionTests):
    CASE_NAME = SACCases.UNDERWATER_BUNKER
    MODULE = 29
    NEXT_INTRO = SACCutsceneLocations.KLUNKS_LAIR_ENTERE_CUTSCENE
