import asyncio
from traceback import format_exc

from CommonClient import logger
from Utils import async_start

from ..constants import CASE_ID_TO_CASE
from .constants import (
    GAME_CONNECT_ATTEMPTS,
    GAME_CONNECT_RETRY_S,
    GAME_NAME,
    PINE_CONNECT_SETTLE_DELAY_S,
    POLL_INTERVAL,
)


class PineMixin:
    """The client side of the game connection. The worker process owns PINE itself."""

    is_connected_to_game: bool = False
    game_initialized: bool = False
    game_configured: bool = False
    last_server_message: str | None = None

    async def disconnect_from_game(self) -> None:
        self.is_connected_to_game = False
        self.game_initialized = False
        async with self._pine_lock:
            try:
                await self._worker.request("disconnect")
            except Exception:
                logger.warning("[SAC] Worker could not restore the loader barrier. "
                               "Restart the game if loading is held.", exc_info=True)

    async def _connection_state(self) -> bool:
        async with self._pine_lock:
            return await self._worker.request("connection_state")

    async def connect_to_game(self) -> tuple[bool, str | None]:
        """Try once to connect to the patched game; on failure, also say why."""
        async with self._pine_lock:
            return await self._worker.request("connect", self._pine_port)

    def request_game_reconnect(self) -> None:
        self._connect_attempts = 0
        self._reconnect_requested.set()

    async def _wait_for(self, event: asyncio.Event, timeout: float | None = None) -> None:
        """Wait for `event`, the client exiting or `timeout`, whichever comes first."""
        waits = [asyncio.create_task(event.wait()), asyncio.create_task(self.exit_event.wait())]
        try:
            await asyncio.wait(waits, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for wait in waits:
                wait.cancel()

    async def _retry_game_connection(self) -> None:
        """Retry, saying why only when the reason changes, then wait for /reconnect."""
        ready, reason = await self.connect_to_game()
        if ready:
            self._connect_attempts = 0
            self._connect_reason = None
            return
        if reason != self._connect_reason:
            self._connect_reason = reason
            logger.warning(f"Could not connect to {GAME_NAME}: {reason}")
        self._connect_attempts += 1
        self._reconnect_requested.clear()
        if self._connect_attempts < GAME_CONNECT_ATTEMPTS:
            await self._wait_for(self._reconnect_requested, GAME_CONNECT_RETRY_S)
            return
        logger.warning(f"Unable to connect to {GAME_NAME}. Type /reconnect to try again.")
        self._connect_reason = None
        await self._wait_for(self._reconnect_requested)

    async def _lose_game_connection(self) -> None:
        was_connected = self.is_connected_to_game
        await self.disconnect_from_game()
        if was_connected:
            logger.info(f"Lost connection to {GAME_NAME}. Reconnecting...")

    async def game_watcher(self) -> None:
        """Keep PCSX2 connected and poll the game until the client exits."""
        logger.info(f"Starting {GAME_NAME} Connector")
        while not self.exit_event.is_set():
            if self._worker.broken or self._worker.closed:
                logger.error("[SAC] Game worker stopped; restart the client (and the game if loading is held).")
                return
            try:
                connected_to_server = self.slot is not None and self.game_configured
                if self.slot is not None:
                    self.last_server_message = None
                elif self.last_server_message is None:
                    self.last_server_message = "Waiting for player to connect to server"
                    logger.info(self.last_server_message)

                if not await self._connection_state():
                    if self.is_connected_to_game:
                        await self._lose_game_connection()
                    await self._retry_game_connection()
                    continue

                if not self.is_connected_to_game:
                    logger.info(f"Connected to {GAME_NAME}")
                    self.is_connected_to_game = True
                    self._settle_pending = True
                    if not connected_to_server:
                        logger.info("Waiting for server connection...")

                if connected_to_server:
                    if not self.game_initialized:
                        await self._init_game()
                        self.game_initialized = True
                    await self._poll_game()

            except ConnectionError:
                await self._lose_game_connection()
            except Exception:
                logger.error(format_exc())
                await self.disconnect_from_game()

            await asyncio.sleep(POLL_INTERVAL)
        logger.info(f"{GAME_NAME} Client Shutdown")
    async def _init_game(self) -> None:
        if self._settle_pending:
            await asyncio.sleep(PINE_CONNECT_SETTLE_DELAY_S)
            self._settle_pending = False
        async with self._pine_lock:
            self._store_game_state(await self._worker.request("tick", self._checked_location_names()))
        self._maybe_scout_vendor()
        await self._apply_received_items()

    async def _poll_game(self) -> None:
        async with self._pine_lock:
            self._store_game_state(await self._worker.request("tick", self._checked_location_names()))
            await self._sync_ring_link(self._game_state.get("ring_link", 0))
            await self._apply_trap_link()
        self._maybe_scout_vendor()
        await self._apply_received_items()

    def _store_game_state(self, state) -> None:
        self._game_state = state
        case = CASE_ID_TO_CASE.get(state.get("case_id"))
        if case is not None:
            self.current_planet = case.planet

    def _append_location_by_name(self, name: str) -> bool:
        """Queue a location check; return False if `name` isn't a location in this seed."""
        loc_id = self._location_name_to_id.get(name)
        if loc_id is None:
            if name not in self._warned_missing_locations:
                self._warned_missing_locations.add(name)
                logger.warning(f"[SAC] Unknown location {name!r}")
            return False
        if loc_id in self._locally_checked_locations or loc_id in self.checked_locations:
            return True
        if loc_id not in self.server_locations:
            if name not in self._warned_missing_locations:
                self._warned_missing_locations.add(name)
                logger.warning(f"[SAC] {name!r} isn't a location in this seed. Was it generated with these options?")
            return False
        self._locally_checked_locations.add(loc_id)
        async_start(self.check_locations({loc_id}))
        return True
