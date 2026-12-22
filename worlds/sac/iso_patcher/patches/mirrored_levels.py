"""Mirror the main PS2 camera when the retail Mirrored Levels cheat is active."""
from worlds.sac.constants import Cheats
from worlds.sac.iso_patcher.toolchain import mips as m
from worlds.sac.iso_patcher.toolchain.asm import jump, packed
from worlds.sac.iso_patcher.toolchain.symbols import require

from .level_plan import LevelPlan
from .native_layouts import cheat_root_pointer

# DISPLAY_SetupProjection reads the main render target from g_pMcpGlobals.
MAIN_TARGET = 0x1C094
PROJECTION = 0x1C0


def _mirror_projection(globals_ptr: int, cheat_ptr: int, resume: int) -> bytes:
    # s1 is the source matrix. v1 points to a fresh copy in the command buffer.
    # Leave the cached projection alone so successive frames never alternate.
    asm = m.Assembler(*m.li32(m.T0, globals_ptr), m.lw(m.T0, 0, m.T0))
    # lw sign-extends the low half of the target offset.
    asm.branch(m.beq(m.T0, m.ZERO, 0), "done", delay=m.lui(m.T1, (MAIN_TARGET + 0x8000) >> 16))
    asm.emit(m.addu(m.T0, m.T0, m.T1), m.lw(m.T0, MAIN_TARGET & 0xFFFF, m.T0))
    asm.emit(m.addiu(m.T1, m.S1, -PROJECTION))
    asm.branch(m.bne(m.T0, m.T1, 0), "done")
    asm.emit(*m.li32(m.T0, cheat_ptr), m.lw(m.T0, 0, m.T0))
    asm.branch(m.beq(m.T0, m.ZERO, 0), "done")
    asm.emit(m.lw(m.T0, Cheats.BITS, m.T0), m.andi(m.T0, m.T0, Cheats.MIRRORED_LEVELS))
    asm.branch(m.beq(m.T0, m.ZERO, 0), "done")
    # Toggle the sign bit of the little-endian float at matrix[0][0].
    asm.emit(m.lbu(m.T0, 3, m.V1), m.xori(m.T0, m.T0, 0x80), m.sb(m.T0, 3, m.V1))
    asm.label("done")
    asm.emit(jump(resume), m.ld(m.S1, 8, m.SP))
    return asm.code()


def build_mirrored_levels(plan: LevelPlan) -> None:
    begin, upload, globals_ptr = require(
        plan.symbols, "BeginRenderTarget__14AglPrimCmndBuf",
        "AddProjMatrix__14AglPrimCmndBufRC6AMtx44", "g_pMcpGlobals")
    site = upload + 0x68
    cursor = m.lw(m.V1, 0x10, m.S0)
    if (plan.image.read(begin + 0x24, 8) != packed([jump(upload, True), m.addiu(m.A1, m.A1, PROJECTION)])
            or plan.image.word(upload + 0x18) != m.daddu(m.S1, m.A1, m.ZERO)
            or plan.image.read(site - 4, 16) != packed([
                m.addiu(m.A2, m.ZERO, 64), cursor, m.ld(m.S1, 8, m.SP), m.addiu(m.V1, m.V1, 64)])):
        raise RuntimeError("Unexpected PS2 projection upload layout")
    root = cheat_root_pointer(plan.image, plan.symbols)
    hook = plan.arena.allocate(_mirror_projection(globals_ptr, root, site + 8))
    plan.patches.extend(plan.capture([(site, packed([jump(hook), cursor]))]))
