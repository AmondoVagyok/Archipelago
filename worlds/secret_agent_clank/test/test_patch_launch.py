import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import Utils

from ..patcher import launch
from ..patcher.container import SACPatch
from .test_container import fixture_patch, stub_ratchet_actors


class TestPatchLaunch(unittest.TestCase):
    def test_brand_variants_have_distinct_cached_iso_paths(self):
        patch = SACPatch(str(self.patch_file))
        patch.build = {"build_id": "sac-iso-v1-0123456789abcdef01234567"}
        self.assertNotEqual(launch.patched_iso_path(patch, "archipelago"),
                            launch.patched_iso_path(patch, "multiworldgg"))

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        patch, self.clean, self.expected = fixture_patch(self.folder)
        stub_ratchet_actors(self)
        patch.player, patch.player_name = 1, "Agent"
        patch_folder = self.folder / "Seed files"
        patch_folder.mkdir()
        self.patch_file = patch_folder / "slot.apsac"
        patch.write(str(self.patch_file))
        self.target = patch_folder / "Secret Agent Clank AP cdef01234567.iso"

    def prepare(self, clean_iso_path):
        with mock.patch.object(launch, "clean_iso_path", clean_iso_path):
            return asyncio.run(launch.prepare_iso(str(self.patch_file), gui=False))

    def test_multiworldgg_gets_its_menu(self):
        with mock.patch.object(Utils, "instance_name", "MultiworldGG", create=True):
            _, iso = self.prepare(mock.Mock(return_value=str(self.clean)))
        self.assertEqual(iso.parent, self.patch_file.parent)
        self.assertEqual(iso.read_bytes(), self.expected["multiworldgg"].read_bytes())

    def test_patches_once_then_reuses_the_iso(self):
        patch, iso = self.prepare(mock.Mock(return_value=str(self.clean)))
        self.assertEqual((iso, patch.player_name), (self.target, "Agent"))
        self.assertEqual(iso.read_bytes(), self.expected["archipelago"].read_bytes())

        # The next seed on the same build shouldn't need the clean ISO at all.
        not_called = mock.Mock(side_effect=AssertionError("asked for the clean ISO"))
        self.assertEqual(self.prepare(not_called)[1], self.target)

    def test_patch_in_another_folder_gets_its_own_iso(self):
        source = mock.Mock(return_value=str(self.clean))
        _, first = self.prepare(source)
        other = self.folder / "Another seed.apsac"
        other.write_bytes(self.patch_file.read_bytes())
        self.patch_file = other
        _, second = self.prepare(source)
        self.assertEqual(second, other.with_name(first.name))
        self.assertEqual(source.call_count, 2)
        self.assertEqual(first.read_bytes(), second.read_bytes())


class StartGameTests(unittest.TestCase):
    def start(self, iso_start=True, pcsx2="C:/PCSX2/pcsx2-qt.exe", popen=None):
        options = mock.Mock(iso_start=iso_start)
        if isinstance(pcsx2, BaseException):
            type(options).pcsx2_path = mock.PropertyMock(side_effect=pcsx2)
        else:
            options.pcsx2_path = pcsx2
        settings = mock.Mock(secret_agent_clank_options=options)
        popen = popen or mock.Mock()
        with mock.patch.object(launch, "get_settings", return_value=settings), \
                mock.patch.object(launch.subprocess, "Popen", popen):
            launch.start_game(Path("game.iso"))
        return popen

    def test_boots_the_iso_with_the_saved_pcsx2(self):
        self.start().assert_called_once_with(["C:/PCSX2/pcsx2-qt.exe", "game.iso"])

    def test_iso_start_off_never_asks_for_pcsx2(self):
        self.start(iso_start=False, pcsx2=AssertionError("asked for PCSX2")).assert_not_called()

    def test_cancelled_prompt_or_broken_program_only_logs(self):
        self.start(pcsx2=FileNotFoundError()).assert_not_called()
        self.start(popen=mock.Mock(side_effect=OSError("missing"))).assert_called_once()
