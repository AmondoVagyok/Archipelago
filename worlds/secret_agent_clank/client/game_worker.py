"""Runs in a child process that owns Core and the PINE connection."""
import logging
import traceback

from rule_builder.rules import False_

from ..constants import (
    CASE_ID_TO_CASE,
    RING_LINK_BASE_DEFAULT,
    GoalOptions,
    MissionsOptions,
    RingLinkBehaviorOptions,
)
from ..core import Core
from ..core.patches.identity import WrongPatchedGame
from ..locations import LOCATION_NAME_TO_ID
from ..options import Goal
from ..patcher.release import load_runtime_build
from ..pypine import Pine
from ..rules import VENDOR_REQUIREMENTS
from ..vendor_logic import VendorLogic
from .constants import EXPECTED_GAME_ID, GAME_NAME
from .other_ratchet_games import GAME_ID_TO_OTHER_RATCHET
from .vendor_scouts import VendorScouts

CONNECTION_COMMANDS = ("connection_state", "connect", "disconnect", "shutdown")


class GameRuntime:
    """Owns PINE and Core. Connection handling follows the RaC3 client's GameInterface."""

    current_game: str = "None"
    connect_error: str | None = None
    emulator_connected: bool = False

    def __init__(self, emit, *, permanent_build=None):
        self.emit = emit
        self.identity = None
        self.connected = False
        self.allowed = set()
        self.data = {}
        self.pine = Pine()
        self.pine_port = 28011
        self.permanent_build = load_runtime_build() if permanent_build is None else permanent_build
        self._make_core()

    def _make_core(self):
        self.core = Core(self.pine, log=lambda message: self.event("log", message),
                         debug=lambda message: self.event("debug", message), permanent_build=self.permanent_build)
        self.scouts = VendorScouts(LOCATION_NAME_TO_ID)
        self.core.vendor_rewards.scouts = self.scouts
        self.core.native_runtime.configure_vendors(
            name for name, rule in VENDOR_REQUIREMENTS.items() if not isinstance(rule, False_))
        self.core.wire(
            send_location=self.location,
            send_deathlink=lambda cause: self.event("death", {"cause": cause, "planet": self._planet_name()}),
            death_amnesty=lambda: int(self.data.get("death_amnesty", 0)),
            death_link_enabled=lambda: bool(self.data.get("death_link", False)),
            on_goal=lambda: self.event("goal", None),
            missions_all=lambda: self.data.get("all_missions", MissionsOptions.LEVEL_COMPLETION) == MissionsOptions.ALL,
            on_bolt_state_changed=lambda delivered, pending: self.event("bolts", (delivered, pending)),
        )
        self.core.stealth.on_count = lambda counts: self.event("stealth", counts)

    def event(self, kind, value):
        self.emit(kind, value, self.identity)

    def _planet_name(self):
        case = CASE_ID_TO_CASE.get(self.core.case.case_id)
        return case.planet if case else None

    def location(self, name):
        if name in self.allowed:
            self.event("location", name)
        return False

    def connect_to_game(self):
        """Connect to PCSX2, then check it is running the patched game. Failures set connect_error."""
        pine_help = ("Couldn't reach PCSX2. Check PINE is enabled in its global and game settings, "
                     "and restart PCSX2 if you changed them.")
        try:
            self.pine.connect()
        except Pine.ConnectionError:
            self.emulator_connected = False
            self.connect_error = pine_help
            return
        except Pine.DuplicateConnectionError:
            self.emulator_connected = False
            self.connect_error = "Another connection to PCSX2's PINE slot is already open."
            return
        if not self.pine.is_connected():
            self.emulator_connected = False
            self.connect_error = pine_help
            return
        if not self.emulator_connected:
            self.event("log", "Connected to PCSX2 Emulator")
        self.emulator_connected = True
        self.current_game = "None"
        try:
            self.verify_game_version()
        except (RuntimeError, OSError) as error:
            self.connect_error = f"PCSX2 stopped responding ({error})."
            self.emulator_connected = False

    def disconnect_from_game(self):
        """Close Core while the patched game is still verified, then drop the PINE socket."""
        try:

            if self.connected:
                self.core.native_runtime.verify()
                self.core.close()
        finally:
            self.pine.disconnect()
            self.connected = False
            self.core.case.is_ready = False
            self.current_game = "None"
            self.emulator_connected = False


    def verify_game_version(self) -> bool:
        """Whether PCSX2 is running Secret Agent Clank from this world's patched ISO."""
        try:
            game_id = self.pine.get_game_id()
        except OSError as error:
            self.connect_error = f"PCSX2 stopped responding ({error})."
            return False
        if not game_id.strip("\x00"):
            self.connect_error = f"PCSX2 is open, but {GAME_NAME} isn't running."
            return False
        if game_id != self.current_game:
            self.connected = False
            if game_id == EXPECTED_GAME_ID:
                self.current_game = game_id
                self.event("log", "Version Detected: US release")
            else:
                self.current_game = "None"
                other_ratchet_game = GAME_ID_TO_OTHER_RATCHET.get(game_id)
                self.connect_error = (f"PCSX2 is running {other_ratchet_game or game_id}, not {GAME_NAME}.")
                return False
        if not self.connected:
            try:
                self.core.native_runtime.verify()
            except WrongPatchedGame as error:
                self.connect_error = f"{error}. Boot the patched ISO from your .apsac file."
                return False
            self.event("log", f"[SAC] Verified patched ISO {self.permanent_build['build_id']}. "
                              "Native patches are installed on disc.")
            self.connected = True
        return True

    def get_connection_state(self) -> bool:
        """Whether the patched game is connected. Never raises."""
        try:
            if not self.pine.is_connected():
                return False
            return self.verify_game_version()
        except (RuntimeError, OSError):
            return False

    def _connection_command(self, command, payload):
        if command == "connection_state":
            return self.get_connection_state()
        if command == "connect":
            if payload is not None and payload != self.pine_port:
                self.disconnect_from_game()
                self.pine.set_slot(payload)
                self.pine_port = payload
            self.connect_error = None
            self.connect_to_game()
            ready = self.get_connection_state()
            return ready, None if ready else self.connect_error
        self.disconnect_from_game()
        return None

    def dispatch(self, command, payload):
        if command in CONNECTION_COMMANDS:
            return self._connection_command(command, payload)
        w = self.core
        if self.connected:
            try:
                identity = w.native_runtime.verify()
            except Exception:
                # Don't touch memory that failed verification.
                w.native_runtime.close(disarm=False)
                w.case.is_ready = False
                self.pine.disconnect()
                self.connected = False
                raise
            if identity != w.native_runtime.bound or not w.native_runtime._gameplay_settled(require_current=False):
                w.case.is_ready = False
                if command in ("effect", "reset_traps", "death", "ring_link"):
                    return False
        if command == "configure":
            identity, data, allowed = payload
            if data.get("iso_patch_abi", 1) != self.permanent_build["abi"]:
                raise RuntimeError("This seed requires a different SAC ISO patch ABI; update the world and client.")
            changed = identity != self.identity
            if changed and self.identity is not None:
                self.disconnect_from_game()
                self._make_core()
                w = self.core
            self.identity, self.data, self.allowed = identity, dict(data), set(allowed)
            if changed:
                w.notifications.queue.clear()
            w.stealth.configure(dict(data.get("stealth_cases", {})), reset=changed)
            w.bolt_rewards.enabled = False
            self.scouts.rewards.clear()
            w.native_runtime.ap_connected = True
            w.native_runtime.starting_case.configure(data)
            w.progression.configure(data)
            w.location_hooks.omni_mode = int(data.get("omni_key", 0))
            w.ring_link.configure(int(data.get("ring_link_behavior", RingLinkBehaviorOptions.ITEMS)),
                                  int(data.get("bolt_multiplier", 1)),
                                  int(data.get("ring_link_base", RING_LINK_BASE_DEFAULT)))
            w.vendor_logic = VendorLogic(data["vendor_rules"]) if "vendor_rules" in data else None
            w.native_runtime.available_vendor_locations = frozenset() if w.vendor_logic is not None else None
            w.keycards.hunt.enabled = bool(data.get("keycard_hunt", False))
            w.skins.configure(data)
            w.weapon_mods.configure(data)
            w.wrench.enabled = bool(data.get("progressive_wrench", False))
            w.planet_cases = data.get("planet_cases")
            w.traps.durations.update(data.get("trap_duration", {}))
            w.goal = int(data.get("goal", GoalOptions.DEFEAT_KLUNK))
            w.pick_and_mix_goals = (tuple(Goal.from_any(name).value for name in data.get("pick_and_mix_goals", ()))
                                    if w.goal == GoalOptions.PICK_AND_MIX else None)
            w._goal_sent = False
            w.native_runtime.vendor_locations = self.allowed
            w.skill_points.allowed_locations = self.allowed
            w.ratchet_challenges.allowed_locations = self.allowed
            return None
        if command == "tick":
            if not self.connected:
                raise ConnectionError("PINE is not connected")
            if self.pine.get_game_id() != EXPECTED_GAME_ID:
                self.disconnect_from_game()
                raise ConnectionError("PCSX2 changed games")
            w.sync_from_ap(set(payload))
            w.tick()
            return {"vendor_active": w.vendor.active, "vendor_cases": tuple(w.vendor_cases),
                    "vendor_locations": (tuple(w.native_runtime.available_vendor_locations)
                                         if w.native_runtime.available_vendor_locations is not None else None),
                    "case_id": w.case.case_id, "ring_link": w.ring_link.poll(w.bolt_balance())}
        if command == "sync":
            w.sync_from_ap(set(payload))
        elif command == "items":
            inventory, notifications = payload
            w.apply_inventory(**inventory)
            for notification in notifications:
                w.notifications.enqueue(*notification)
        elif command == "sent":
            w.notifications.enqueue_sent(*payload)
        elif command == "effect":
            return w.activate_effect(payload) if self.connected else False
        elif command == "ring_link":
            return w.receive_ring_link(payload) if self.connected else False
        elif command == "ring_link_base":
            w.ring_link.set_base(payload)
            return w.ring_link.base
        elif command == "reset_traps":
            return w.reset_traps() if self.connected else False
        elif command == "death":
            if not self.connected:
                return False
            w.notifications.enqueue_death(*payload)
            return w.case.receive_death()
        elif command == "death_sent":
            w.notifications.enqueue_death_sent(payload)
        elif command == "death_enabled":
            self.data["death_link"] = payload
        elif command == "ap_connected":
            w.native_runtime.ap_connected = payload
        elif command == "bolts":
            w.bolt_rewards.configure(**payload)
        elif command == "stealth":
            w.stealth.load(payload)
            w.stealth.on_count(dict(w.stealth.counts))
        elif command == "scouts":
            self.scouts.rewards = payload
        elif command == "menu_status":
            hinted, reachable = payload
            w.menu_rewards.hinted = frozenset(hinted)
            w.menu_rewards.reachable = None if reachable is None else frozenset(reachable)
        elif command == "diagnostic":
            return self.diagnostic(*payload)
        else:
            raise ValueError(f"Unknown game-worker command: {command}")
        return None

    def diagnostic(self, command):
        w = self.core
        if command == "sac_info":
            barrier = w.native_runtime.startup_barrier
            loader = None
            if self.connected:
                addresses = (barrier.SIGNATURE_START, barrier.STATE, barrier.STATUS, barrier.TARGET, barrier.HANDLE,
                             0x206324, 0x206328, 0x206338)
                loader = dict(zip(
                    ("barrier_instruction", "state", "status", "target", "handle",
                     "requested_module", "current_module", "game_state"),
                    (f"0x{value:08X}" for value in self.pine.batch_read_int32(addresses)), strict=True))
            return {"case_id": w.case.case_id, "inventory_initialized": w._inventory_initialized,
                    "hooks_installed": w.location_hooks.installed,
                    "loader": loader, "startup_barrier_attached": barrier.attached,
                    "reload_requested": w.native_runtime.reload_requested,
                    "stealth_loaded": w.stealth.loaded,
                    "stealth_cases": len(w.stealth.cases),
                    "awaiting_start": w.native_runtime.awaiting_start,
                    "generation": w.native_runtime.generation,
                    "owned_equipment": sorted(name for name, owned in w._owned_equipment().items() if owned),
                    "missions": repr(w.missions)}
        raise ValueError(f"Unknown diagnostic: {command}")


def worker_main(connection, runtime_factory=GameRuntime):
    """One blocking command at a time, with events interleaved in the reply stream."""
    runtime = None
    def emit(kind, value, identity=None):
        connection.send(("event", kind, value, identity))

    class ForwardLog(logging.Handler):
        def emit(self, record):
            emit("log", self.format(record))

    handler = ForwardLog()
    logger = logging.getLogger("CommonClient")
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        runtime = runtime_factory(emit)
        while True:
            command, payload = connection.recv()
            try:
                result = runtime.dispatch(command, payload)
                connection.send(("result", result))
            except Exception:
                connection.send(("error", traceback.format_exc()))
            if command == "shutdown":
                break
    except (EOFError, BrokenPipeError, OSError):
        pass
    finally:
        try:
            if runtime is not None:
                runtime.disconnect_from_game()
        finally:
            logger.removeHandler(handler)
            connection.close()
