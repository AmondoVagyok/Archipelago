import struct
import unittest
from dataclasses import dataclass
from types import SimpleNamespace
from unittest.mock import Mock, call

from worlds.sac.constants import (
    CASE_LABELS,
    KEYCARD_ITEMS,
    PROGRESSIVE_WRENCH,
    STEALTH_CASES,
    WRENCH,
    SacColours,
    VendorRow,
    stealth_location_name,
)
from worlds.sac.constants.options import QwarkSkinOptions, RatchetSkinOptions
from worlds.sac.constants.text_box import MULTI_LINE, fit_text
from worlds.sac.constants.text_colours import TRAP_FLAG
from worlds.sac.core.iso_helpers import GAME_STATE
from worlds.sac.core.patches.identity import WrongPatchedGame, layout_code, verify_level
from worlds.sac.core.patches.keycard_hunt import TREEHOUSE_MODULE, KeycardHunt
from worlds.sac.core.patches.mailbox import publish
from worlds.sac.core.patches.menu_rewards import MenuRewards
from worlds.sac.core.patches.mission_failure import MissionFailure
from worlds.sac.core.patches.notifications import (
    HINT,
    HOLD_FRAMES,
    ITEM,
    MESSAGE_FRAMES,
    URGENT,
    ItemNotifications,
    death_text,
    receipt_text,
)
from worlds.sac.core.patches.skins import Skins
from worlds.sac.core.patches.stealth import StealthState
from worlds.sac.core.patches.vendor_catalog import HIDDEN, VendorCatalog
from worlds.sac.core.patches.vendor_rewards import AP_ICON_ID, VendorRewards
from worlds.sac.core.patches.wrench import WRENCH_MODS, WrenchProgression
from worlds.sac.iso_patcher.layouts import (
    Address,
    Code,
    KeycardHuntLayout,
    MenusLayout,
    MissionFailureLayout,
    PresentationLayout,
    SkinsLayout,
    StealthLayout,
    VendorCatalogLayout,
    VendorDescriptor,
    WrenchLayout,
)
from worlds.sac.locations import CASE_REGIONS


def gameplay(module):
    return [module, 0xFFFFFFFF, 3]


class Memory:
    """A fake PINE over a flat byte array, with the batch calls the patches use."""

    def __init__(self, size=0x4000):
        self.data = bytearray(size)

    def batch_read(self, reads):
        return [int.from_bytes(self.data[address:address + size], "little") for size, address in reads]

    def batch_write(self, writes):
        for size, address, data in writes:
            self.data[address:address + size] = data

    def read_int32(self, address):
        return int.from_bytes(self.data[address:address + 4], "little")

    def read_blocks(self, spans):
        return [bytes(self.data[address:address + length]) for address, length in spans]


class KeycardHuntTests(unittest.TestCase):
    def setUp(self):
        self.pine = Mock()
        self.hunt = KeycardHunt(self.pine)
        self.hunt.bind(KeycardHuntLayout(table=Address(100), pointer_address=Address(200),
                                         enable_address=Address(104), code=Code(Address(300), b"\1")))

    def test_writes_only_changes(self):
        name, bit = next(iter(KEYCARD_ITEMS.items()))
        self.hunt.enabled = True
        self.hunt.receive([name])
        self.pine.batch_read.return_value = [*gameplay(TREEHOUSE_MODULE), 1 << bit, 0]
        self.hunt.sync()
        self.pine.batch_read.assert_called_with([*GAME_STATE, (4, 100), (4, 104)])
        self.pine.batch_write_int32.assert_called_once_with([(104, 1)])
        self.pine.batch_read.return_value = [*gameplay(TREEHOUSE_MODULE), 1 << bit, 1]
        self.hunt.sync()
        self.pine.batch_write_int32.assert_called_once()

    def test_waits_for_gameplay(self):
        self.pine.batch_read.return_value = [5, 0xFFFFFFFF, 3, 7, 7]
        self.hunt.sync()
        self.pine.batch_write_int32.assert_not_called()

    def test_config_blocks(self):
        self.hunt.mask = 5
        self.assertEqual(self.hunt.config_blocks(), [(100, struct.pack("<I", 5)), (104, struct.pack("<I", 0))])
        self.hunt.bind(None)
        self.assertEqual(self.hunt.config_blocks(), [])
        self.hunt.sync()
        self.pine.batch_read.assert_not_called()


class WrenchTests(unittest.TestCase):
    def setUp(self):
        self.pine = Mock()
        self.wrench = WrenchProgression(self.pine)
        self.wrench.bind(3, WrenchLayout(ownership_address=Address(100), power_address=Address(104)))

    def test_receive(self):
        self.wrench.receive([PROGRESSIVE_WRENCH] * 3)
        self.assertTrue(self.wrench.has_wrench)
        self.assertEqual(self.wrench.mods, frozenset(WRENCH_MODS[:2]))
        self.wrench.receive([WRENCH.powers[3].name])
        self.assertFalse(self.wrench.has_wrench)
        self.assertEqual(self.wrench.mods, {WRENCH.powers[3].name})
        self.wrench.enabled = True
        self.assertEqual(self.wrench.entitlements(), {power.slot: power is WRENCH.powers[3] for power in WRENCH.powers})

    def test_locked_and_unowned_power(self):
        self.wrench.enabled = True
        self.pine.batch_read.return_value = [*gameplay(3), 1, 2]
        self.wrench.sync()
        self.pine.batch_write_int32.assert_called_once_with([(100, 0), (104, 0)])

    def test_owned_power_kept(self):
        self.wrench.enabled = True
        self.wrench.receive([PROGRESSIVE_WRENCH] * 2)
        self.pine.batch_read.return_value = [*gameplay(3), 1, 1]
        self.wrench.sync()
        self.pine.batch_write_int32.assert_not_called()

    def test_disabled_allows_everything(self):
        self.pine.batch_read.return_value = [*gameplay(3), 0, 4]
        self.wrench.sync()
        self.pine.batch_write_int32.assert_called_once_with([(100, 1)])


class MissionFailureTests(unittest.TestCase):
    def test_latch(self):
        pine = Memory()
        failure = MissionFailure(pine)
        self.assertFalse(failure.active())
        failure.bind(MissionFailureLayout(site=Code(Address(0x100), bytes(8)), code=Code(Address(0x200), bytes(4)),
                                          flag=Address(0x300)))
        self.assertFalse(failure.active())
        pine.data[0x300:0x304] = struct.pack("<I", 0x108)
        self.assertTrue(failure.active())
        self.assertTrue(failure.active())


@dataclass(frozen=True)
class _Layout:
    identity: bytes
    identity_address: Address
    keycard_hunt: KeycardHuntLayout | None
    mission_failure: MissionFailureLayout | None
    nested: tuple[Code, ...] = ()


class VerifyLevelTests(unittest.TestCase):
    def setUp(self):
        self.pine = Memory()
        self.pine.data[0x10:0x14] = b"SAC!"
        self.pine.data[0x100:0x104] = b"\1\2\3\4"
        self.pine.data[0x200:0x202] = b"\5\6"
        self.layout = _Layout(
            identity=b"SAC!", identity_address=Address(0x10),
            keycard_hunt=KeycardHuntLayout(table=Address(0), pointer_address=Address(0), enable_address=Address(0),
                                           code=Code(Address(0x100), b"\1\2\3\4")),
            mission_failure=None, nested=(Code(Address(0x200), b"\5\6"),))

    def test_collects_every_code(self):
        self.assertEqual([code.address for code in layout_code(self.layout)], [0x100, 0x200])

    def test_passes(self):
        verify_level(self.pine, self.layout)

    def test_changed_code(self):
        self.pine.data[0x201] = 0
        with self.assertRaisesRegex(WrongPatchedGame, "code differs"):
            verify_level(self.pine, self.layout)

    def test_wrong_level(self):
        self.pine.data[0x10] = 0
        with self.assertRaisesRegex(WrongPatchedGame, "not this patched build"):
            verify_level(self.pine, self.layout)


class StealthTests(unittest.TestCase):
    def setUp(self):
        self.case = next(iter(STEALTH_CASES))
        self.pine = Mock()
        self.stealth = StealthState(self.pine)
        self.stealth.configure({self.case: 3})
        self.stealth.bind(9, StealthLayout(case=self.case, counter=Address(100), site=Code(Address(0), b"\1"),
                                           code=Code(Address(4), b"\1")))

    def name(self, n):
        return stealth_location_name(self.case, n)

    def test_count_from_server_checks(self):
        self.stealth.sync_from_ap({self.name(1), self.name(3)})
        self.assertEqual(self.stealth.counts[self.case], 1)
        self.assertEqual(self.stealth.config_blocks(), [(100, struct.pack("<I", 1))])
        self.stealth.sync_from_ap({self.name(1), self.name(2), self.name(3)})
        self.assertEqual(self.stealth.checks(), (self.name(1), self.name(2), self.name(3)))

    def test_poll_restores_and_reports(self):
        self.stealth.sync_from_ap({self.name(1), self.name(2)})
        self.pine.batch_read.return_value = [*gameplay(9), 0]
        self.stealth.poll()
        self.pine.batch_write_int32.assert_called_once_with([(100, 2)])
        self.pine.batch_read.return_value = [*gameplay(9), 3]
        self.stealth.poll()
        self.assertEqual(self.stealth.checks(), (self.name(1), self.name(2), self.name(3)))
        self.pine.batch_write_int32.assert_called_once()

    def test_unconfigured_case_ignored(self):
        self.stealth.configure({})
        self.stealth.bind(9, StealthLayout(case=self.case, counter=Address(100), site=Code(Address(0), b"\1"),
                                           code=Code(Address(4), b"\1")))
        self.assertEqual(self.stealth.config_blocks(), [])
        self.stealth.poll()
        self.pine.batch_read.assert_not_called()


class SkinsTests(unittest.TestCase):
    def test_config_blocks(self):
        skins = Skins(Mock())
        skins.configure({"ratchet_skins": RatchetSkinOptions.ROBO_RATCHET, "qwark_skins": QwarkSkinOptions.COWBOY})
        self.assertEqual(skins.config_blocks(), [])
        skins.bind(SkinsLayout(config_address=Address(100), actor_path=Address(0), pointer_address=Address(0)))
        (address, data), = skins.config_blocks()
        self.assertEqual(address, 100)
        self.assertEqual(data[0], 7)
        self.assertEqual(data[2], QwarkSkinOptions.COWBOY)
        self.assertEqual(len(data), 4)


class VendorCatalogTests(unittest.TestCase):
    def setUp(self):
        self.pine = Mock()
        self.catalog = VendorCatalog(self.pine)
        self.catalog.bind(VendorCatalogLayout(
            case_descriptors=(VendorDescriptor(address=Address(10), name="Case A", unchecked=1),
                              VendorDescriptor(address=Address(18), name="Case A", unchecked=3)),
            location_descriptors=(VendorDescriptor(address=Address(10), name="Offer", unchecked=1),
                                  VendorDescriptor(address=Address(18), name="Titan", unchecked=3)),
            challenge_descriptors=frozenset({Address(18)})))

    def test_by_case(self):
        self.assertEqual(self.catalog.desired({"Case A"}, None, 0), [(10, 1), (18, HIDDEN)])
        self.assertEqual(self.catalog.desired({"Case A"}, None, 1), [(10, 1), (18, 3)])
        self.assertEqual(self.catalog.desired(set(), None, 1), [(10, HIDDEN), (18, HIDDEN)])

    def test_by_location_writes_changes(self):
        self.pine.batch_read.return_value = [1, 1]
        self.catalog.sync(set(), {"Offer", "Titan"}, 0)
        self.pine.batch_read.assert_called_once_with([(1, 10), (1, 18)])
        self.pine.batch_write_int8.assert_called_once_with([(18, 3)])


class MailboxTests(unittest.TestCase):
    def test_publish_order(self):
        pine = Mock()
        publish(pine, 100, 7, [(104, b"\1\2\3\4")])
        self.assertEqual(pine.method_calls, [call.write_int32(100, 0), call.write_bytes(104, b"\1\2\3\4"),
                                             call.write_int32(100, 7)])


class VendorRewardsTests(unittest.TestCase):
    def setUp(self):
        self.pine = Mock()
        self.pine.read_int32.return_value = 0
        self.vendor = Mock(active=True)
        self.vendor.header.return_value = (0x1000, 2, 0)
        self.rewards = VendorRewards(self.pine, self.vendor, Mock())
        self.rewards.bind(PresentationLayout(mailbox=Address(0x500), timer=Address(0x600)))
        self.reward = SimpleNamespace(item_name="Thing", recipient_name="Someone", flags=0)

    def row(self, index, weapon, icon):
        return SimpleNamespace(index=index, node_type=1, weapon_id=weapon, mod_id=0, icon=icon)

    def test_icons_follow_row_identity(self):
        scouted = {5: self.reward}
        self.rewards.scouts = SimpleNamespace(for_row=lambda row: scouted.get(row.weapon_id))
        self.vendor.read_items.return_value = [self.row(0, 5, 12), self.row(1, 6, 13)]
        self.rewards.tick()
        self.pine.batch_write_int32.assert_any_call([(0x1004, AP_ICON_ID)])
        # The menu rebuilt its rows in another order, and the offer is gone.
        scouted.clear()
        self.vendor.read_items.return_value = [self.row(0, 6, 13), self.row(1, 5, AP_ICON_ID)]
        self.rewards.tick()
        self.pine.batch_write_int32.assert_any_call([(0x1000 + VendorRow.STRIDE + VendorRow.ICON, 12)])

    def test_publishes_selected_reward(self):
        self.rewards.scouts = SimpleNamespace(for_row=lambda row: self.reward)
        self.vendor.read_items.return_value = [self.row(0, 5, AP_ICON_ID)]
        self.rewards.tick()
        self.pine.write_bytes.assert_called_once()
        self.assertEqual(self.pine.write_bytes.call_args.args[0], 0x504)
        self.assertEqual(self.pine.write_int32.call_args.args, (0x500, 0x1000))


class MenuRewardsTests(unittest.TestCase):
    def test_case_summary_published(self):
        pine = Mock()
        menu = MenuRewards(pine)
        menu.tick(14, set(), set(), None)
        pine.batch_read_int32.assert_not_called()
        menu.bind(MenusLayout(mailbox=Address(0x700)))
        selected = next(label for label, case in CASE_LABELS.items() if case in CASE_REGIONS)
        case = CASE_LABELS[selected]
        allowed = {loc.name for loc in CASE_REGIONS[case].locations}
        pine.batch_read_int32.return_value = [selected, 0, 0]
        pine.read_int32.return_value = selected
        menu.tick(14, allowed, set(), None)
        self.assertEqual(pine.write_bytes.call_args.args[0], 0x70C)
        self.assertEqual(pine.write_int32.call_args.args, (0x708, selected))
        pine.batch_read_int32.return_value = [selected, 0, selected]
        pine.write_bytes.reset_mock()
        menu.tick(14, allowed, set(), None)
        pine.write_bytes.assert_not_called()


class NotificationTests(unittest.TestCase):
    def test_texts(self):
        expected = (b"Received " + SacColours.GREEN.wrap(b"Gadget") + b" from "
                    + SacColours.ORANGE.code + b"Someone")
        self.assertEqual(receipt_text("Gadget", "Someone", 0), expected)
        self.assertNotIn(b"\n", death_text("Someone", "fell"))
        self.assertTrue(death_text("Someone", "fell").endswith(SacColours.RED.code + b"fell"))

    def test_long_text_is_truncated_as_a_whole(self):
        item, sender = "Gadget " * 20, "Someone " * 10
        text = receipt_text(item, sender, 0)
        self.assertIn(item.encode(), text)
        self.assertIn(sender.encode(), text)
        _, shown = fit_text(MULTI_LINE, text, multiline=True)
        self.assertTrue(shown.endswith(b"..."))
        self.assertEqual(shown.count(b"..."), 1)

    def test_urgent_first_and_window_stays_open(self):
        iso = Mock()
        iso.draw_multiline_textbox.side_effect = [True, True, False, True, True, True]
        notifications = ItemNotifications()
        notifications.enqueue("A", "P")
        notifications.enqueue_hint("B", "Q", "Somewhere")
        notifications.enqueue("Trap", "P", TRAP_FLAG)
        notifications.enqueue_death("P", "fell")
        notifications.tick()
        notifications.bind(iso)
        for _ in range(6):
            notifications.tick()
        calls = iso.draw_multiline_textbox.call_args_list
        shown = [(drawn.args[0], drawn.args[2]) for drawn in calls]
        self.assertEqual(shown[0], (death_text("P", "fell"), URGENT))
        self.assertEqual(shown[1], (receipt_text("Trap", "P", TRAP_FLAG), URGENT))
        self.assertEqual(shown[2], shown[3])
        self.assertEqual(shown[3], (receipt_text("A", "P"), ITEM))
        self.assertEqual(shown[4][1], HINT)
        self.assertEqual(len(calls), 5)
        self.assertFalse(notifications.queue)
        for drawn in calls:
            self.assertEqual(drawn.args[1], MESSAGE_FRAMES + HOLD_FRAMES)
            self.assertEqual(drawn.kwargs["replace_within"], HOLD_FRAMES)
