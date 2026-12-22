"""Stable DeathLink reason shared by the game reader and client."""
MISSION_FAILURE = "mission_failure"

# Clank's State vtables that mean he is dying, and the cause each reports.
CLANK_DEATHS = {
    "_vt$5Death": "died",
    "_vt$11FallToDeath": "fell to their death",
    "_vt$10ClankDrown": "drowned",
    "_vt$11MissionFail": MISSION_FAILURE,
    "_vt$15MissionFailFall": MISSION_FAILURE,
}
