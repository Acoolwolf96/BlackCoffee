import unittest
from unittest.mock import patch

from blackcoffeeclient.satellite import (
MetricID,
build_ping,
build_get_metric
)

from blackcoffeeclient.ground_station import(
GroundStationFrame, GroundStationProtocolError,
calculate_crc, encode_frame, decode_frame,
build_command_frame, decode_ack, decode_response_frame
)


class TestCRC(unittest.TestCase):
    """Verify ground station CRC32 calculations."""

    def test_standard_crc(self):
        self.assertEqual(
            calculate_crc(b"123456789"), 0xCBF43926
        )

    def test_empty_data(self):
        self.assertEqual(calculate_crc(b""), 0x00000000)

    def test_frame_with_payload(self):
        data = bytes.fromhex(
            "47 53 01 00 00 00 2A "
            "00 00 01 9B 76 DA A8 00 "
            "00 06 "
            "01 02 03 04 05 06"
        )

        self.assertEqual(calculate_crc(data), 0x7900EF8A)

    def test_frame_without_payload(self):
        data = bytes.fromhex(
            "47 53 01 00 00 00 2A "
            "00 00 01 9B 76 DA A8 57 "
            "00 00"
        )

        self.assertEqual(calculate_crc(data), 0x56153A8C)


class TestFrameEncoding(unittest.TestCase):
    """Verify ground station frame construction and payload limits."""

    def test_frame_with_payload(self):
        payload = bytes.fromhex("01 02 03 04 05 06")

        expected = bytes.fromhex(
            "47 53 01 00 00 00 2A "
            "00 00 01 9B 76 DA A8 00 "
            "00 06 "
            "01 02 03 04 05 06 "
            "79 00 EF 8A"
        )

        self.assertEqual(
            encode_frame(42, 0x019B76DAA800, payload),
            expected,
        )

    def test_empty_payload(self):
        expected = bytes.fromhex(
            "47 53 01 00 00 00 2A "
            "00 00 01 9B 76 DA A8 57 "
            "00 00 "
            "56 15 3A 8C"
        )

        self.assertEqual(
            encode_frame(42, 0x019B76DAA857, b""),
            expected,
        )

    def test_maximum_payload(self):
        frame = encode_frame(42, 0, bytes(256))

        self.assertEqual(len(frame), 277)
        self.assertEqual(frame[15:17], b"\x01\x00")

    def test_oversized_payload(self):
        with self.assertRaises(ValueError):
            encode_frame(42, 0, bytes(257))

class TestFrameDecoding(unittest.TestCase):
    """Verify ground station frame decoding and validation."""

    def test_decode_frame(self):
        frame = bytes.fromhex(
            "47 53 01 00 00 00 2A "
            "00 00 01 9B 76 DA A8 00 "
            "00 06 "
            "01 02 03 04 05 06 "
            "79 00 EF 8A"
        )

        expected = GroundStationFrame(
            sequence=42,
            timestamp=0x019B76DAA800,
            payload=bytes.fromhex("01 02 03 04 05 06"),
        )

        self.assertEqual(decode_frame(frame), expected)

    def test_empty_payload(self):
        frame = bytes.fromhex(
            "47 53 01 00 00 00 2A "
            "00 00 01 9B 76 DA A8 57 "
            "00 00 "
            "56 15 3A 8C"
        )

        expected = GroundStationFrame(
            sequence=42,
            timestamp=0x019B76DAA857,
            payload=b"",
        )

        self.assertEqual(decode_frame(frame), expected)

    def test_frame_too_short(self):
        with self.assertRaisesRegex(
            GroundStationProtocolError, "Frame too short"
        ):
            decode_frame(bytes(20))

    def test_invalid_magic(self):
        frame = bytearray(encode_frame(42, 0, b""))
        frame[0] = 0x00

        with self.assertRaisesRegex(
            GroundStationProtocolError, "Invalid magic bytes"
        ):
            decode_frame(bytes(frame))

    def test_invalid_version(self):
        frame = bytearray(encode_frame(42, 0, b""))
        frame[2] = 0x02

        with self.assertRaisesRegex(
            GroundStationProtocolError, "Invalid protocol version"
        ):
            decode_frame(bytes(frame))

    def test_oversized_payload(self):
        frame = bytearray(encode_frame(42, 0, b""))
        frame[15:17] = bytes.fromhex("01 01")

        with self.assertRaisesRegex(
            GroundStationProtocolError, "Payload exceeds max payload size"
        ):
            decode_frame(bytes(frame))

    def test_payload_length_mismatch(self):
        frame = bytearray(encode_frame(42, 0, b""))
        frame[15:17] = bytes.fromhex("00 01")

        with self.assertRaisesRegex(
            GroundStationProtocolError, "Payload length mismatch"
        ):
            decode_frame(bytes(frame))

    def test_crc_mismatch(self):
        frame = bytearray(encode_frame(42, 0, b""))
        frame[-1] ^= 0x01

        with self.assertRaisesRegex(
            GroundStationProtocolError, "CRC32 mismatch"
        ):
            decode_frame(bytes(frame))

    def test_maximum_payload(self):
        payload = bytes(256)
        frame = encode_frame(42, 0, payload)

        self.assertEqual(decode_frame(frame).payload, payload)


class TestCommandFrame(unittest.TestCase):
    """Verify command encapsulation and timestamp generation."""

    def test_ping_command_frame(self):
        packet = build_ping(10)
        frame = decode_frame(build_command_frame(42, packet))

        self.assertEqual(frame.sequence, 42)
        self.assertEqual(frame.payload, packet)

    def test_get_metric_command_frame(self):
        packet = build_get_metric(10, MetricID.UPTIME)
        frame = decode_frame(build_command_frame(43, packet))

        self.assertEqual(frame.sequence, 43)
        self.assertEqual(frame.payload, packet)

    def test_command_timestamp(self):
        with patch(
            "blackcoffeeclient.ground_station.time.time_ns",
            return_value=1_700_000_000_123_000_000,
        ):
            frame = decode_frame(
                build_command_frame(42, build_ping(10))
            )

        self.assertEqual(frame.timestamp, 1_700_000_000_123)

    def test_empty_command_payload(self):
        with self.assertRaisesRegex(
            ValueError, "Command payload cannot be empty"
        ):
            build_command_frame(42, b"")

class TestAckFrame(unittest.TestCase):
    """Verify acknowledgement frame validation."""

    def test_valid_ack(self):
        frame = encode_frame(42, 1000, b"")
        ack = decode_ack(frame)

        self.assertEqual(ack.sequence, 42)
        self.assertEqual(ack.timestamp, 1000)
        self.assertEqual(ack.payload, b"")

    def test_ack_with_payload(self):
        frame = encode_frame(42, 1000, b"\x01")

        with self.assertRaisesRegex(
            GroundStationProtocolError, "ACK payload must be empty"
        ):
            decode_ack(frame)


class TestResponseFrame(unittest.TestCase):
    """Verify response frame validation."""

    def test_valid_response(self):
        packet = bytes.fromhex("7E 81 04 0A 00 00 00 8F")
        frame = encode_frame(1, 1500, packet)

        response = decode_response_frame(frame)

        self.assertEqual(response.sequence, 1)
        self.assertEqual(response.timestamp, 1500)
        self.assertEqual(response.payload, packet)

    def test_empty_response(self):
        frame = encode_frame(1, 1500, b"")

        with self.assertRaisesRegex(
            GroundStationProtocolError,
            "Response payload cannot be empty",
        ):
            decode_response_frame(frame)