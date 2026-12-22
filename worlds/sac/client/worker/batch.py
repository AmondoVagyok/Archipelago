import struct

from worlds.sac.pypine import Pine


class TickBatch:
    """Pine with writes held until flush(), as RaC3's write_batcher does, so a tick reaches PCSX2 as one batch write.

    Write through `pine` directly when the game must see a value before the next read.
    """

    def __init__(self, pine: Pine) -> None:
        self.pine = pine
        self.writes: dict[tuple[int, int], bytes] = {}

    def __getattr__(self, name):
        if name == "pine":
            raise AttributeError(name)
        return getattr(self.pine, name)

    def queue(self, size: int, address: int, data: bytes) -> None:
        self.writes[(address, size)] = data

    def _pending(self, size: int, address: int) -> int | None:
        data = self.writes.get((address, size))
        return None if data is None else Pine.from_bytes(data)

    def read_int8(self, address: int) -> int:
        pending = self._pending(1, address)
        return self.pine.read_int8(address) if pending is None else pending

    def read_int32(self, address: int) -> int:
        pending = self._pending(4, address)
        return self.pine.read_int32(address) if pending is None else pending

    def write_int8(self, address: int, value: int) -> None:
        self.queue(1, address, Pine.to_bytes(value, 1))

    def write_int32(self, address: int, value: int) -> None:
        self.queue(4, address, Pine.to_bytes(value, 4))

    def write_float(self, address: int, value: float) -> None:
        self.queue(4, address, struct.pack("<f", value))

    def write_bytes(self, address: int, data: bytes) -> None:
        for size, chunk in Pine._chunks(address, len(data)):
            self.queue(size, chunk, data[chunk - address:chunk - address + size])

    def batch_write(self, writes: list[tuple[int, int, bytes]]) -> None:
        for size, address, data in writes:
            self.queue(size, address, data)

    def batch_write_int8(self, operations: list[tuple[int, int]]) -> None:
        for address, value in operations:
            self.write_int8(address, value)

    def batch_write_int32(self, operations: list[tuple[int, int]]) -> None:
        for address, value in operations:
            self.write_int32(address, value)

    def flush(self) -> None:
        writes, self.writes = self.writes, {}
        if writes:
            self.pine.batch_write([(size, address, data) for (address, size), data in writes.items()])

    def discard(self) -> None:
        self.writes.clear()

    def disconnect(self) -> None:
        try:
            self.flush()
        except (ConnectionError, OSError, RuntimeError):
            self.discard()
        finally:
            self.pine.disconnect()
