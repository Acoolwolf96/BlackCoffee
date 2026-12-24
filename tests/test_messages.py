import unittest

from blackcoffeeclient.ground_station import GroundStationFrame
from blackcoffeeclient.satellite import (
    PacketType,
    MetricID,
    ErrorCode,
    SatelliteProtocolError,
)
from blackcoffeeclient.messages import (
    MessageKind,
    classify_message,
    MessageHistory,
)


class TestMessageClassification(unittest.TestCase):
    """Verify incoming message classification and validation."""

    def test_pong_message(self):
        packet = bytes.fromhex("7E 81 04 0A 00 00 00 8F")
        frame = GroundStationFrame(1, 1000, packet)

        message = classify_message(frame)

        self.assertEqual(message.kind, MessageKind.PONG)
        self.assertEqual(message.packet_type, PacketType.PONG)
        self.assertEqual(message.correlation_id, 10)
        self.assertEqual(message.frame, frame)

    def test_metric_message(self):
        packet = bytes.fromhex(
            "7E 82 07 0A 00 00 00 02 D8 0E 7B"
        )
        frame = GroundStationFrame(2, 1000, packet)

        message = classify_message(frame)

        self.assertEqual(message.kind, MessageKind.METRIC_RESPONSE)
        self.assertEqual(message.correlation_id, 10)
        self.assertEqual(message.metric_id, MetricID.BATTERY_VOLTAGE)
        self.assertEqual(message.value, 3800)

    def test_error_message(self):
        packet = bytes.fromhex("7E FF 05 0A 00 00 00 01 0F")
        frame = GroundStationFrame(3, 1000, packet)

        message = classify_message(frame)

        self.assertEqual(message.kind, MessageKind.ERROR)
        self.assertEqual(message.correlation_id, 10)
        self.assertEqual(message.error_code, ErrorCode.UNKNOWN_METRIC)

    def test_unattributed_error(self):
        packet = bytes.fromhex("7E FF 05 00 00 00 00 02 06")
        frame = GroundStationFrame(4, 1000, packet)

        message = classify_message(frame)

        self.assertEqual(message.kind, MessageKind.ERROR)
        self.assertEqual(message.correlation_id, 0)
        self.assertEqual(message.error_code, ErrorCode.BAD_PACKET)

    def test_unrecognized_message(self):
        packet = bytes.fromhex("7E 90 04 4A 01 00 00 DF")
        frame = GroundStationFrame(5, 1000, packet)

        message = classify_message(frame)

        self.assertEqual(message.kind, MessageKind.UNRECOGNIZED)
        self.assertEqual(message.packet_type, 0x90)
        self.assertEqual(message.frame, frame)
        self.assertIsNone(message.correlation_id)
        self.assertIsNone(message.metric_id)
        self.assertIsNone(message.value)
        self.assertIsNone(message.error_code)

    def test_corrupted_message(self):
        packet = bytes.fromhex("7E 81 04 0A 00 00 00 FF")
        frame = GroundStationFrame(6, 1000, packet)

        with self.assertRaisesRegex(
            SatelliteProtocolError, "Checksum mismatch"
        ):
            classify_message(frame)

    def test_corrupted_unrecognized_message(self):
        packet = bytes.fromhex("7E 90 04 4A 01 00 00 FF")
        frame = GroundStationFrame(7, 1000, packet)

        with self.assertRaisesRegex(
            SatelliteProtocolError, "Checksum mismatch"
        ):
            classify_message(frame)


class TestMessageHistory(unittest.TestCase):
    """Verify message retention, capacity and statistics."""

    def setUp(self):
        self.history = MessageHistory(capacity=3)

        self.pong = classify_message(
            GroundStationFrame(
                1, 1000,
                bytes.fromhex("7E 81 04 0A 00 00 00 8F"),
            )
        )

        self.unrecognized = classify_message(
            GroundStationFrame(
                2, 2000,
                bytes.fromhex("7E 90 04 4A 01 00 00 DF"),
            )
        )

        self.error = classify_message(
            GroundStationFrame(
                3, 3000,
                bytes.fromhex("7E FF 05 0A 00 00 00 01 0F"),
            )
        )

    def test_initial_state(self):
        self.assertEqual(self.history.messages, ())
        self.assertEqual(self.history.total_recorded, 0)
        self.assertEqual(self.history.evicted_count, 0)

    def test_record_message(self):
        self.history.record(self.pong)

        self.assertEqual(self.history.messages, (self.pong,))
        self.assertEqual(self.history.total_recorded, 1)

    def test_message_counts(self):
        self.history.record(self.pong)
        self.history.record(self.unrecognized)
        self.history.record(self.unrecognized)

        self.assertEqual(self.history.count(MessageKind.PONG), 1)
        self.assertEqual(
            self.history.count(MessageKind.UNRECOGNIZED), 2
        )
        self.assertEqual(self.history.count(MessageKind.ERROR), 0)

    def test_maximum_capacity(self):
        self.history.record(self.pong)
        self.history.record(self.unrecognized)
        self.history.record(self.error)

        self.assertEqual(len(self.history.messages), 3)
        self.assertEqual(self.history.evicted_count, 0)

    def test_oldest_message_evicted(self):
        self.history.record(self.pong)
        self.history.record(self.unrecognized)
        self.history.record(self.error)
        self.history.record(self.unrecognized)

        self.assertEqual(
            self.history.messages,
            (self.unrecognized, self.error, self.unrecognized),
        )

        self.assertEqual(self.history.evicted_count, 1)
        self.assertEqual(self.history.total_recorded, 4)

    def test_statistics_preserved_after_eviction(self):
        self.history.record(self.pong)

        for _ in range(3):
            self.history.record(self.unrecognized)

        self.assertNotIn(self.pong, self.history.messages)
        self.assertEqual(self.history.count(MessageKind.PONG), 1)
        self.assertEqual(self.history.total_recorded, 4)

    def test_invalid_capacity(self):
        for capacity in (0, -1):
            with self.subTest(capacity=capacity):
                with self.assertRaisesRegex(
                    ValueError,
                    "Message history capacity must be positive",
                ):
                    MessageHistory(capacity=capacity)

    def test_history_snapshot(self):
        self.history.record(self.pong)
        snapshot = self.history.messages

        self.history.record(self.error)

        self.assertEqual(snapshot, (self.pong,))
        self.assertEqual(len(self.history.messages), 2)


