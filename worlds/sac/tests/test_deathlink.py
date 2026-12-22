"""Mission failure reporting across the native latch, player and client boundaries."""
import unittest
from unittest.mock import Mock, call

from worlds.sac.constants.deathlink import DEATH_MESSAGES, DeathCause
from worlds.sac.core.deathlink import DeathTracker
from worlds.sac.iso_patcher.layouts import Address, Code, MissionFailureLayout


class DeathTrackerTests(unittest.TestCase):
    def setUp(self):
        self.pine = Mock()
        self.player = Mock(state_offset=None)
        self.player.death_state_sample.return_value = None
        self.tracker = DeathTracker(self.pine, self.player)
        self.tracker.on_death = Mock()
        self.tracker.on_respawn = Mock()
        self.tracker.bind(MissionFailureLayout(site=Code(Address(0x100), bytes(8)),
                                               code=Code(Address(0x200), bytes(4)), flag=Address(0x300)))
        self.pine.read_int32.return_value = 0

    def test_failure_wins_over_animation_and_restart(self):
        self.player.death_state_sample.return_value = (1, DeathCause.DROWNED)
        self.pine.read_int32.return_value = 0x108
        self.assertTrue(self.tracker.check_failure())
        self.assertFalse(self.tracker.poll())
        self.pine.read_int32.return_value = 0x104
        self.assertFalse(self.tracker.check_failure())
        self.tracker.on_death.assert_called_once_with(DeathCause.MISSION_FAILURE)
        self.player.death_state_sample.assert_not_called()

    def test_retry_without_module_reload(self):
        for value in (0x108, 0x108, 0, 0x108):
            self.pine.read_int32.return_value = value
            self.tracker.poll()
        self.tracker.on_respawn.assert_called_once()
        self.assertEqual(self.tracker.on_death.call_args_list, [call(DeathCause.MISSION_FAILURE)] * 2)

    def test_unbind_does_not_read_old_level(self):
        self.tracker.bind(None)
        self.assertFalse(self.tracker.check_failure())
        self.pine.read_int32.assert_not_called()

    def test_remote_death_never_echoes(self):
        self.tracker.received()
        self.tracker.poll()
        self.pine.read_int32.return_value = 0x108
        self.tracker.poll()
        self.tracker.on_death.assert_not_called()
        self.pine.read_int32.return_value = 0
        self.tracker.poll()
        self.tracker.on_respawn.assert_called_once()

    def test_player_failure_without_latch(self):
        self.player.death_state_sample.return_value = (1, DeathCause.MISSION_FAILURE)
        self.assertTrue(self.tracker.poll())
        self.tracker.on_death.assert_called_once_with(DeathCause.MISSION_FAILURE)

    def test_ordinary_death(self):
        self.pine.read_int32.return_value = 0x104
        self.player.death_state_sample.return_value = (1, DeathCause.DROWNED)
        self.tracker.poll()
        self.tracker.on_death.assert_called_once_with("drowned")

    def test_client_wording(self):
        for cause in DeathCause:
            options = {template.format(player="Niall", planet="Boltaire", operative="Clank")
                       for template in DEATH_MESSAGES[cause]}
            for _ in range(50):
                self.assertIn(cause.message("Niall", "Boltaire", "Clank"), options)
            for template in DEATH_MESSAGES[cause]:
                self.assertTrue(template.endswith((".", "?", "!")), template)

    def test_ordinary_death_without_a_player_sample_is_not_a_failure(self):
        self.pine.read_int32.return_value = 0x104
        self.assertTrue(self.tracker.poll())
        self.tracker.on_death.assert_called_once_with("died")


class FailurePatchTests(unittest.TestCase):
    def test_native_tokens_and_failure_prompt(self):
        from worlds.sac.iso_patcher.patches.level_plan import LevelPlan
        from worlds.sac.iso_patcher.patches.mission_failure import build_mission_failure
        from worlds.sac.iso_patcher.toolchain import mips as m
        from worlds.sac.iso_patcher.toolchain.asm import jump, packed, words
        from worlds.sac.iso_patcher.toolchain.image import ModuleImage
        from worlds.sac.iso_patcher.toolchain.module_arena import ModuleArena

        base = 0x328B00
        symbols = {
            "PLAYER_PlayerIsDeadRequestLevelRestart__FP6PLAYER": base + 0x100,
            "DamController_UpdateFailScene__FP4Moby": base + 0x140,
            "HighStakesGBController_Update__FP4Mobyf": base + 0x200,
            "GetStr__Fi": base + 0x800,
        }
        loaded = bytearray(4096)
        loaded[0x100:0x108] = loaded[0x140:0x148] = packed([0x27BDFFF0, 0xFFB00000])
        loaded[0x788:0x790] = packed([jump(base + 0x800, True), m.addiu(m.A0, m.ZERO, 0x3F7)])
        arena = ModuleArena(base, loaded, 0x900)
        plan = LevelPlan(ModuleImage(base, loaded), symbols, 15, False, arena)
        layout = build_mission_failure(plan)
        flag, player, dam, high_stakes = arena.patches
        self.assertEqual(flag.address, layout.flag)
        self.assertEqual(words(player.replacement)[5:7], m.li32(m.T1, layout.site.address + 4))
        for hook in (dam, high_stakes):
            self.assertEqual(words(hook.replacement)[:2], m.li32(m.T1, layout.site.address + 8))
        # The prompt still receives its native string ID in the untouched delay slot.
        self.assertEqual(plan.patches[-1].address, base + 0x788)
        self.assertEqual(len(plan.patches[-1].replacement), 4)
