import asyncio
import unittest
from unittest.mock import patch

from ..client import pine_mixin
from ..client.pine_mixin import PineMixin


class _Client(PineMixin):
    def __init__(self, reasons=None):
        self.exit_event = asyncio.Event()
        self._reconnect_requested = asyncio.Event()
        self._connect_attempts = 0
        self._connect_reason = None
        self.reasons = list(reasons or [])
        self.attempts = 0

    async def connect_to_game(self):
        self.attempts += 1
        return False, self.reasons.pop(0) if self.reasons else "PCSX2 is closed."


@patch.object(pine_mixin, "GAME_CONNECT_RETRY_S", 0)
class GameReconnectTests(unittest.IsolatedAsyncioTestCase):
    async def test_reasons_print_once_then_it_waits_for_reconnect(self):
        client = _Client(["PCSX2 is closed.", "PCSX2 is closed.", "Wrong game."])
        with self.assertLogs(pine_mixin.logger, "WARNING") as logs:
            for _ in range(pine_mixin.GAME_CONNECT_ATTEMPTS - 1):
                await client._retry_game_connection()
            waiting = asyncio.create_task(client._retry_game_connection())
            await asyncio.sleep(0.05)
            self.assertFalse(waiting.done())
            client.request_game_reconnect()
            await asyncio.wait_for(waiting, 1)
        self.assertEqual(client.attempts, pine_mixin.GAME_CONNECT_ATTEMPTS)
        messages = [record.getMessage() for record in logs.records]
        self.assertEqual(len(messages), 4)
        self.assertIn("PCSX2 is closed.", messages[0])
        self.assertIn("Wrong game.", messages[1])
        self.assertIn("PCSX2 is closed.", messages[2])
        self.assertIn("/reconnect", messages[3])
        self.assertEqual(client._connect_attempts, 0)

    async def test_exit_ends_the_wait(self):
        client = _Client()
        client._connect_attempts = pine_mixin.GAME_CONNECT_ATTEMPTS - 1
        with self.assertLogs(pine_mixin.logger, "WARNING"):
            waiting = asyncio.create_task(client._retry_game_connection())
            await asyncio.sleep(0.05)
            client.exit_event.set()
            await asyncio.wait_for(waiting, 1)
