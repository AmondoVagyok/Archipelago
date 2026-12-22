"""Mission and player failure set a latch the client reads, for DeathLink."""
from worlds.sac.iso_patcher.layouts import Address, Code, MissionFailureLayout
from worlds.sac.iso_patcher.toolchain import mips as m
from worlds.sac.iso_patcher.toolchain.asm import Patch, jump, packed

from .level_plan import LevelPlan
from .patch_helpers import resume

# Entry instructions, replayed after setting the failure latch. Only
# mission and player failure are hooked, not individual Gadgetbot deaths.
FAILURE_ENTRIES = (
    ("PLAYER_PlayerIsDeadRequestLevelRestart__FP6PLAYER", (0x27BDFFF0, 0xFFB00000)),
    ("Begin__11MissionFail", (0x27BDFFE0, 0x240300A1)),
    ("Begin__15MissionFailFall", (0x27BDFFF0, 0xFFB00000)),
    ("Begin__10QwarkDeath", (0x27BDFFE0, 0xFFB10008)),
    ("Begin__16QwarkFallToDeath", (0x27BDFFF0, 0x24030004)),
    ("Arena_FailChallenge__FP4Moby", (0x24020008, 0x03E00008, 0xA0820045)),
)


def _text(plan: LevelPlan, render, flag):
    get_string = plan.symbols.get("GetStr__Fi")
    site = render + 0x14
    if get_string is None or plan.image.read(site, 8) != packed([jump(get_string, True), m.addiu(m.A0, m.ZERO, 934)]):
        raise RuntimeError("Native Mission Failed renderer changed")
    # Store this call's return address as the latch, then jump on to GetStr
    # with the original arguments. Only t0 changes.
    code = packed([m.lui(m.T0, m.hi(flag)), jump(get_string), m.sw(m.RA, m.lo(flag), m.T0)])
    entry = plan.arena.allocate(code)
    replacement = packed([jump(entry, True)])
    plan.patches.append(Patch(site, packed([jump(get_string, True)]), replacement))
    return site, replacement, entry, code


def _vehicle(plan: LevelPlan, flag, token):
    image, symbols, allocate = plan.image, plan.symbols, plan.arena.allocate
    finish = symbols.get("VehicleChallengeController_ChallengeFinished__FUiUi")
    if finish is None or image.read(finish, 8) == packed([m.jr(m.RA), m.NOP]):
        return  # Non-vehicle modules export an unused-operative stub.
    if image.read(finish, 8) != packed([0x27BDFFE0, 0x24020002]):
        raise RuntimeError("Native vehicle challenge finish changed")
    update = symbols.get("VehicleChallengeController_Update__FP4Mobyf")
    reset = symbols.get("VehicleSectionStarter_Reset__Fv")
    start = symbols.get("VehicleChallengeController_StartChallenge__FUiUi")
    if None in (update, reset, start):
        raise RuntimeError("Native vehicle challenge exports missing")
    # Only the not-enough-rings and out-of-time branches call Reset here.
    # A successful finish calls it from somewhere else.
    for site, store in ((finish + 0x44, 0xA0620000), (update + 0x138, 0xA0500000)):
        original = image.read(site, 8)
        if original[:4] != packed([jump(reset, True)]) or int.from_bytes(original[4:], "little") & 0xFFFF0000 != store:
            raise RuntimeError("Native vehicle challenge failure branch changed")
        entry = allocate(packed([*m.li32(m.T1, token), m.lui(m.T2, m.hi(flag)),
                                 jump(reset), m.sw(m.T1, m.lo(flag), m.T2)]))
        plan.patches.append(Patch(site, original[:4], packed([jump(entry, True)])))
    # Vehicle challenges can restart without reloading the module.
    original = image.read(start, 8)
    if original[:4] != packed([0x27BDFFE0]) or int.from_bytes(original[4:], "little") & 0xFFFF0000 != 0x3C020000:
        raise RuntimeError("Native vehicle challenge start changed")
    entry = allocate(packed([m.lui(m.T0, m.hi(flag)), m.sw(m.ZERO, m.lo(flag), m.T0)])
                     + resume(original, start))
    plan.patches.append(Patch(start, original, packed([jump(entry), m.NOP])))


def build_mission_failure(plan: LevelPlan) -> MissionFailureLayout | None:
    image, symbols, allocate = plan.image, plan.symbols, plan.arena.allocate
    render = symbols.get("CLANK_MissionFailedText__FPv")
    entries = []
    for name, instructions in FAILURE_ENTRIES:
        address = symbols.get(name)
        if address is None:
            continue
        original = packed(instructions)
        if image.read(address, len(original)) != original:
            raise RuntimeError(f"Native failure entry changed: {name}")
        entries.append((address, original))
    giant = symbols.get("Enter__14GCP_DeathStateP16GiantClankPlayer")
    if giant is not None:
        original = image.read(giant, 8)
        if original[:4] != packed([0x27BDFFF0]) or int.from_bytes(original[4:], "little") & 0xFFFF0000 != 0x3C020000:
            raise RuntimeError("Native giant Qwark death entry changed")
        entries.append((giant, original))
    if render is None and not entries:
        return None
    flag = allocate(packed([0]))
    binding = _text(plan, render, flag) if render is not None else None
    token = binding[0] + 8 if binding else entries[0][0] + 8
    for site, original in entries:
        code = packed([*m.li32(m.T1, token), m.lui(m.T0, m.hi(flag)),
                       m.sw(m.T1, m.lo(flag), m.T0)])
        # Two-instruction entries carry on after the hook; the Arena one returns itself.
        code += resume(original, site) if len(original) == 8 else original
        entry = allocate(code)
        replacement = packed([jump(entry), m.NOP])
        plan.patches.append(Patch(site, original[:8], replacement))
        if binding is None:
            binding = site, replacement, entry, code
    bots = symbols.get("GadgetBot_UpdateType__FP8MobyType")
    if bots is not None:
        # s2 counts bots that are alive or still dying, and this fade only
        # runs once it hits zero. Hook it here rather than GadgetBotDeath,
        # which runs for every bot.
        fade = symbols.get("FADEOVERLAY_Refresh__FUiUcUcUcb")
        site = bots + 0x180
        original = packed([jump(fade, True), m.dmove(m.T0, m.ZERO)]) if fade else b""
        if not fade or image.word(bots + 0x168) != 0x1640000E or image.read(site, 8) != original:
            raise RuntimeError("Native Gadgetbot squad failure changed")
        # t0 is the fade's fifth argument, so leave it and RA alone.
        entry = allocate(packed([*m.li32(m.T1, token), m.lui(m.T2, m.hi(flag)),
                                 jump(fade), m.sw(m.T1, m.lo(flag), m.T2)]))
        plan.patches.append(Patch(site, original[:4], packed([jump(entry, True)])))
    _vehicle(plan, flag, token)
    site, replacement, entry, code = binding
    return MissionFailureLayout(site=Code.span(site, len(replacement)), code=Code.span(entry, len(code)),
                                flag=Address(flag))
