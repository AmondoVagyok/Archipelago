class GameState:
    REQUESTED_MODULE = 0x206324
    CURRENT_MODULE = 0x206328
    STATE = 0x206338
    # REQUESTED_MODULE holds this while no level load is pending.
    NO_PENDING_LOAD = 0xFFFFFFFF
    # STATE during gameplay, the only time RAM syncs write to a level.
    GAMEPLAY = 3


class ResidentLoader:
    """The resident ELF's level loader, which the ISO's startup barrier hooks."""
    STATE = 0x1AAE3C
    STATUS = 0x19EF04
    TARGET = 0x1AAE78
    HANDLE = 0x1AAE5C
    # Loader checks the client arms per poll, about once a frame: roughly 10 seconds.
    LEASE = 600
    SIGNATURE_START = 0x103BB8
    SIGNATURE = (0x0C0400A6, 0, 0x2404FFFF, 0x1044006B, 0x3C020020,
                 0x24030005, 0x24426320, 0xAE43AE3C, 0xAC510018,
                 0x0C04107A, 0xAC440004)
