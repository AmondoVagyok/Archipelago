"""DeathLink wording stays in the client so the game only reports what happened."""
from worlds.sac.constants.deathlink import MISSION_FAILURE


def mission_failure_message(player: str, planet: str) -> str:
    return f"{player} failed a mission on {planet}."


def death_message(player: str, planet: str, cause: str | None) -> str:
    if cause == MISSION_FAILURE:
        return mission_failure_message(player, planet)
    return f"{player} {cause or 'died'} on {planet}."
