import asyncio

from worlds.sac.client.worker import Command, Event

from .base import ClientFeature


class StealthMixin(ClientFeature):
    """Keeps stealth takedown counts in DataStorage, loaded before the game starts sending checks."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._stealth_load: asyncio.Task | None = None

    def _cancel_stealth_load(self) -> None:
        if self._stealth_load is not None:
            self._stealth_load.cancel()
            self._stealth_load = None

    def _on_slot_connected(self, new_slot):
        super()._on_slot_connected(new_slot)
        self._cancel_stealth_load()

    def _on_server_closed(self):
        super()._on_server_closed()
        self._cancel_stealth_load()

    async def _on_game_configured(self):
        await super()._on_game_configured()
        if not self.slot_data.get("stealth_cases"):
            return
        self._stealth_load = asyncio.create_task(self._load_stealth_counts())
        try:
            await self._stealth_load
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():
                raise

    async def _load_stealth_counts(self) -> None:
        values = await self.storage.load({"stealth_cases": {}})
        if values is not None:
            await self._worker.request(Command.LOAD_STEALTH, values["stealth_cases"])

    def _on_worker_event(self, kind, value):
        super()._on_worker_event(kind, value)
        if kind == Event.STEALTH:
            self.storage.save({"stealth_cases": value}, operation="update")
