import unittest

from worlds.sac.client.worker.batch import TickBatch


class FakePine:
    def __init__(self):
        self.memory = bytearray(64)
        self.sent = []

    def batch_read(self, reads):
        return [int.from_bytes(self.memory[address:address + size], "little") for size, address in reads]

    def batch_write(self, writes):
        self.sent.append(list(writes))
        for size, address, data in writes:
            self.memory[address:address + size] = data


class TickBatchTests(unittest.TestCase):
    def setUp(self):
        self.pine = FakePine()
        self.batch = TickBatch(self.pine)

    def test_reads_see_queued_writes(self):
        self.pine.memory[8:12] = (0x11223344).to_bytes(4, "little")
        self.batch.write_int8(9, 0xAA)
        self.assertEqual(self.batch.batch_read_int32([8]), [0x1122AA44])
        self.assertEqual(self.batch.batch_read([(1, 9), (4, 8)]), [0xAA, 0x1122AA44])
        self.assertEqual(self.batch.read_int32(8), 0x1122AA44)
        self.assertEqual(self.batch.read_bytes(8, 4), bytes((0x44, 0xAA, 0x22, 0x11)))
        self.assertEqual(self.pine.sent, [])

    def test_later_write_wins_and_rewrite_moves_last(self):
        self.batch.write_int32(0, 1)
        self.batch.write_int32(4, 2)
        self.batch.write_int8(0, 7)
        self.batch.write_int32(0, 3)
        self.assertEqual(self.batch.read_int32(0), 3)
        self.batch.flush()
        addresses = [(size, address) for size, address, _ in self.pine.sent[0]]
        self.assertEqual(addresses, [(4, 4), (1, 0), (4, 0)])
        self.assertEqual(int.from_bytes(self.pine.memory[0:4], "little"), 3)


if __name__ == "__main__":
    unittest.main()
