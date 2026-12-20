from dataclasses import dataclass

from rule_builder.rules import CanReachRegion, False_, Has, HasAll, Or, Rule, TWorld
from typing_extensions import override

from ..constants import (
    ALL_CASES,
    EQUIPMENT_DISPLAY_TO_INTERNAL,
    VENDOR_LOCATIONS,
    VENDOR_REQUIREMENT_ITEMS,
    VENDOR_SHOP_ITEMS,
    InfobotsOptions,
)
from .rule_helpers import HasEnemyAccess, has_progressive_planet, region_names

VENDOR_ONLY_ITEM_NAMES: frozenset[str] = frozenset(
    name for name, internal in EQUIPMENT_DISPLAY_TO_INTERNAL.items()
    if internal in VENDOR_LOCATIONS.values()
)

VENDOR_REQUIREMENTS = {
    case.name: HasAll(*VENDOR_REQUIREMENT_ITEMS[case.name]) if case.name in VENDOR_REQUIREMENT_ITEMS else False_()
    for case in ALL_CASES
}


@dataclass
class CaseOwnershipRule(Rule[TWorld], game="Secret Agent Clank"):
    """Whether the player owns the case, worked out the same way as the client does."""

    cases: str

    @override
    def _instantiate(self, world: TWorld) -> Rule.Resolved:
        rule = Has(self.cases)
        if world.options.infobots == InfobotsOptions.PROGRESSIVE_PLANET:
            rule = rule | has_progressive_planet(world, self.cases)
        return rule.resolve(world)


def _stock_rule(case):
    return CanReachRegion(case) & VENDOR_REQUIREMENTS.get(case, False_()) & CaseOwnershipRule(case)


@dataclass
class VendorCaseRule(Rule[TWorld], game="Secret Agent Clank"):
    """A case's stock is listed in every shop, so buying it needs that stock and any shop the player can open."""

    cases: str

    @override
    def _instantiate(self, world: TWorld) -> Rule.Resolved:
        regions = region_names(world)
        if self.cases not in regions:
            return False_().resolve(world)
        shops = [_stock_rule(case) & HasAll(*VENDOR_SHOP_ITEMS.get(case, ()))
                 for case, rule in VENDOR_REQUIREMENTS.items()
                 if case in regions and not isinstance(rule, False_)]
        # Buying anything needs bolts, so the player has to be able to reach enemies.
        return (_stock_rule(self.cases) & Or(*shops) & HasEnemyAccess()).resolve(world)

