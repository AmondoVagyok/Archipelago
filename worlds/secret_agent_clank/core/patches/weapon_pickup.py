from ...constants import NativeFunctions
from ...constants.weapon_order import WeaponSlot
from ..symbols import require
from . import mips as m
from .asm import MARKER, branch, capture, check, jump, packed, words
from .entitlements import Entitlements
from .game_flags import GameFlags
from .patch import PatchSet
from .plan import PatchPlan


class WeaponPickup(PatchSet):
    def _max_security_rewards(self, symbols, getter, recorder):
        # The intro arena re-offers each reward until Ratchet owns it. Call the
        # recorder instead: it returns 2, so the game takes the "already owned" path.
        controller = require(symbols, "Arena1Controller_Update__FP4Mobyf")
        edits = []
        for offset, slot in ((0x4F0, WeaponSlot.SHARDGUN), (0x594, WeaponSlot.WALLOPER)):
            site = controller + offset
            check(self.pine.read_bytes(site, 12)
                  == packed([jump(getter, True), m.addiu(m.A0, m.ZERO, slot), m.bne(m.V0, m.ZERO, 38)]),
                  "Max-Security Cells reward gate changed")
            edits.append((site, packed([jump(recorder, True)])))
        return edits

    def _casino_delivery(self, symbols, wait, getter, table, arena):
        check(arena is not None, "Casino delivery needs level arena space")
        flag = require(symbols, "GLOBAL_GetFlagBit__FUiUc")
        check(self.pine.read_bytes(wait + 0xC4, 12)
              == packed([m.addiu(m.A0, m.ZERO, 0xC6), jump(flag, True), 0x0000282D]),
              "Casino delivery trigger changed")
        wrapper = arena.allocate(self.casino_delivery(wait, getter, flag, table))
        return [(wait + 0xC8, packed([jump(wrapper, True)]))]

    @staticmethod
    def casino_delivery(wait, getter, flag, table):
        # If Clank already owns the Holo-Monocle, record the AP check and skip
        # the delivery the same way a collected pickup does. Otherwise run the
        # game's own flag query.
        slot = WeaponSlot.HOLOMONOCLE
        return packed([
            m.lw(m.T0, 0, m.S3), m.addiu(m.T1, m.ZERO, slot),
            m.bne(m.T0, m.T1, 10), 0,
            jump(getter, True), m.move(m.A0, m.T0),
            m.beq(m.V0, m.ZERO, 6), 0,
            *m.li32(m.T0, table + slot), m.addiu(m.T1, m.ZERO, 2),
            m.sb(m.T1, 0, m.T0), jump(wait + 0x60), m.move(m.A0, m.S2),
            m.addiu(m.A0, m.ZERO, 0xC6), m.move(m.A1, m.ZERO),
            jump(flag, True), 0, jump(wait + 0xD0), 0,
        ])

    def prepare(self, symbols, give, *, pickup_locations, vendor_locations, checked, entitlements,
                vendor_enabled=True, arena_space=None):
        """`give` is the address of WeaponPickup_GiveWeapon."""
        self.patches = []
        p = self.pine
        wait, wait_pickup, getter, setter = require(symbols,
            NativeFunctions.WEAPON_PICKUP_UPDATE_WAIT,
            NativeFunctions.WEAPON_PICKUP_UPDATE_WAIT_FOR_PICKUP,
            NativeFunctions.GADGET_PLAYER_HAS_GADGET,
            NativeFunctions.GADGET_SET_GADGET_OWNERSHIP_STATUS,
        )
        (module, prologue, grant, grant_args, tail, gate, gate_args, collect, collect_args,
         *epilogue) = p.batch_read_int32([
            0x206328, give, give + 0x50, give + 0x54, give + 0x58, wait + 0x50, wait + 0x54,
            wait_pickup + 0x48, wait_pickup + 0x4C, *range(give + 0x278, give + 0x294, 4)])
        check(prologue == 0x27BDFF90, "Pickup prologue changed")
        check(grant == jump(setter, True), "Pickup grant call changed")
        check(grant_args == 0x2CC60002, "Pickup grant arguments changed")
        check(tail == 0x8E450000, "Pickup tail changed")
        check(epilogue == [0xDFB00040, 0xDFB10048, 0xDFB20050, 0xDFB30058,
                           0xDFBF0060, 0x03E00008, 0x27BD0070], "Pickup epilogue changed")
        check(gate == jump(getter, True), "Pickup ownership gate changed")
        check(gate_args == 0x8E640000, "Pickup gate arguments changed")
        check(collect == jump(getter, True), "Collection ownership gate changed")
        check(collect_args == 0x8E040000, "Collection gate arguments changed")
        if vendor_enabled:
            sellable, purchase = require(symbols, NativeFunctions.GADGET_IS_SELLABLE,
                                         NativeFunctions.SCRNVENDOR_PROCESS_PURCHASE)
            sellable_gate, purchase_grant, *purchase_tail, builder_call = p.batch_read_int32([
                sellable + 12, purchase + 0x1EC, purchase + 0x1F4, purchase + 0x1F8, purchase + 0x338])
            check(sellable_gate == jump(getter, True), "Sellable gate changed")
            check(purchase_grant == jump(setter, True), "Purchase grant changed")
            check(purchase_tail == [0x8E430010, 0x24020026], "Purchase tail changed")
            check(builder_call >> 26 == 3, "Vendor rebuild call changed")
            builder = (builder_call & 0x03FFFFFF) << 2
            body = words(p.read_bytes(builder, 0x800))
            check(body[0] == 0x27BDFF70, "Vendor builder changed")
            # Only base-offer ownership calls immediately following IsSellable.
            # Ammo and mod ownership calls retain their gameplay semantics.
            sites = []
            for i, instruction in enumerate(body):
                if instruction != jump(getter, True):
                    continue
                previous_call = next((body[j] for j in range(i - 1, max(-1, i - 7), -1)
                                      if body[j] >> 26 == 3), None)
                if previous_call == jump(sellable, True):
                    sites.append(builder + i * 4)
            check(len(sites) == 4, f"Unexpected base-offer gates: {len(sites)}")

        locations = {"pickup": dict(pickup_locations)}
        if vendor_enabled:
            locations["vendor"] = dict(vendor_locations)
        for mapping in locations.values():
            if any(not 0 <= slot < 40 for slot in mapping):
                raise ValueError("Gadget ids must be between 0 and 39")
        reported = set(checked)
        arena = give + 0x60
        tables = {}
        data = bytearray(MARKER)
        for kind, slots in locations.items():
            tables[kind] = arena + len(data)
            # AP ownership can leave pickup-only weapons unowned. Do not let
            # those become native, zero-cost offers with no vendor check.
            flags = bytearray([4] * 40) if kind == "vendor" and vendor_locations else bytearray(40)
            for slot, name in slots.items():
                flags[slot] = 2 if name in reported else 1
            data.extend(flags)
        routines = {}
        for kind, record in ((kind, record) for kind in locations for record in (False, True)):
            routines[kind, record] = arena + len(data)
            data.extend(GameFlags(p).prepare(
                address=routines[kind, record], table=tables[kind],
                fallback=setter if record else getter, record=record).replacement)
        init_edits = []
        entitlement_table = base = None
        if entitlements is not None:
            base, init, load, restart = require(
                symbols,
                "GADGET_g_GadgetList",
                NativeFunctions.MOBY_INIT_MOBYS,
                NativeFunctions.LEVEL_LOAD_LEVEL,
                NativeFunctions.LEVEL_RESTART,
            )
            sites_words = p.batch_read_int32([load + 0x2F0, load + 0x2F4, restart + 0x12C, restart + 0x130])
            check(sites_words == [jump(init, True), 0] * 2, "Object init call changed")
            entitlement_table = arena + len(data)
            flags = bytearray(44)  # 40 slots, invocation byte, alignment padding
            for slot, value in entitlements.items():
                flags[slot] = 2 if value else 1
            data.extend(flags)
            routine = arena + len(data)
            data.extend(
                Entitlements(p)
                .prepare(address=routine, table=entitlement_table, gadget_base=base, fallback=init)
                .replacement
            )
            init_edits = [(site, packed([jump(routine, True)])) for site in (load + 0x2F0, restart + 0x12C)]
        check(arena + len(data) <= give + 0x278, "Replacement exceeds intercepted tail")
        edits = [
            (give + 0x58, packed([branch(give + 0x58, give + 0x278), 0])),
            (arena, bytes(data)),
            (give + 0x50, packed([jump(routines["pickup", True], True)])),
            (wait + 0x50, packed([jump(routines["pickup", False], True)])),
            (wait_pickup + 0x48, packed([jump(routines["pickup", False], True)])),
        ]
        if vendor_enabled:
            edits.extend(
                [
                    (sellable + 12, packed([jump(routines["vendor", False], True)])),
                    (purchase + 0x1EC, packed([jump(routines["vendor", True], True)])),
                    (purchase + 0x1F4, packed([branch(purchase + 0x1F4, purchase + 0x338), 0])),
                ]
            )
            edits.extend((site, packed([jump(routines["vendor", False], True)])) for site in sites)
        if module == 3:
            edits += self._max_security_rewards(symbols, getter, routines["pickup", True])
        if module == 13:
            edits += self._casino_delivery(symbols, wait, getter, tables["pickup"], arena_space)
        edits.extend(init_edits)
        plan = PatchPlan(
            patches=capture(p, edits),
            locations=locations,
            tables=tables,
            reported=reported,
            marker_address=arena,
            module=module,
            entitlement_table=entitlement_table,
            gadget_base=base,
        )
        self.patches = plan.patches
        self.plan = plan
        return plan
