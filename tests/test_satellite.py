import unittest

from blackcoffeeclient.satellite import\
(SatelliteProtocolError,PacketType, calculate_checksum,
encode_packet, decode_packet, build_ping, MetricID, build_get_metric,
decode_pong, decode_metric_response, decode_error_response,
ErrorCode)


class TestChecksum(unittest.TestCase):
    """Verify satellite checksum calculations."""

    def test_ping_checksum(self):
        payload = bytes.fromhex("0A 00 00 00")

        self.assertEqual(
            calculate_checksum(PacketType.PING, payload),
            0x0F,
        )

    def test_get_metric_checksum(self):
        payload = bytes.fromhex("0A 00 00 00 03")

        self.assertEqual(
            calculate_checksum(PacketType.GET_METRIC, payload),
            0x14,
        )

    def test_checksum_overflow(self):
        payload = bytes.fromhex("FF")

        self.assertEqual(
            calculate_checksum(PacketType.PING, payload),
            0x01,
        )


class TestPacketEncoding(unittest.TestCase):
    """Verify satellite packet construction and payload limits."""

    def test_encode_ping(self):
        payload = bytes.fromhex("0A 00 00 00")
        expected = bytes.fromhex("7E 01 04 0A 00 00 00 0F")

        self.assertEqual(
            encode_packet(PacketType.PING, payload),
            expected,
        )

    def test_encode_get_metric(self):
        payload = bytes.fromhex("0A 00 00 00 03")
        expected = bytes.fromhex("7E 02 05 0A 00 00 00 03 14")

        self.assertEqual(
            encode_packet(PacketType.GET_METRIC, payload),
            expected,
        )

    def test_maximum_payload(self):
        payload = bytes(255)
        packet = encode_packet(PacketType.PING, payload)

        self.assertEqual(len(packet), 259)
        self.assertEqual(packet[2], 255)

    def test_oversized_payload(self):
        with self.assertRaises(ValueError):
            encode_packet(PacketType.PING, bytes(256))


class TestPacketDecoding(unittest.TestCase):
    """Verify satellite packet decoding and validation."""

    def test_decode_pong(self):
        packet = bytes.fromhex("7E 81 04 0A 00 00 00 8F")

        packet_type, payload = decode_packet(packet)

        self.assertEqual(packet_type, PacketType.PONG)
        self.assertEqual(payload, bytes.fromhex("0A 00 00 00"))

    def test_packet_too_short(self):
        packet = bytes.fromhex("7E 81 04")

        with self.assertRaisesRegex(
            SatelliteProtocolError, "Packet too short"
        ):
            decode_packet(packet)

    def test_invalid_sync_byte(self):
        packet = bytes.fromhex("00 81 04 0A 00 00 00 8F")

        with self.assertRaisesRegex(
            SatelliteProtocolError, "Invalid sync byte"
        ):
            decode_packet(packet)

    def test_payload_length_mismatch(self):
        packet = bytes.fromhex("7E 81 05 0A 00 00 00 8F")

        with self.assertRaisesRegex(
            SatelliteProtocolError, "Payload length mismatch"
        ):
            decode_packet(packet)

    def test_checksum_mismatch(self):
        packet = bytes.fromhex("7E 81 04 0A 00 00 00 FF")

        with self.assertRaisesRegex(
            SatelliteProtocolError, "Checksum mismatch"
        ):
            decode_packet(packet)


class TestPingCommand(unittest.TestCase):
    """Verify PING construction and correlation ID encoding."""

    def test_build_ping(self):
        expected = bytes.fromhex("7E 01 04 0A 00 00 00 0F")

        self.assertEqual(build_ping(10), expected)

    def test_ping_byte_order(self):
        packet = build_ping(0x12345678)

        self.assertEqual(
            packet[3:7],
            bytes.fromhex("78 56 34 12"),
        )

    def test_negative_correlation_id(self):
        with self.assertRaises(OverflowError):
            build_ping(-1)

    def test_oversized_correlation_id(self):
        with self.assertRaises(OverflowError):
            build_ping(2**32)

class TestGetMetricCommand(unittest.TestCase):
    """Verify GET_METRIC construction and input validation."""

    def test_build_get_metric(self):
        expected = bytes.fromhex("7E 02 05 0A 00 00 00 03 14")

        self.assertEqual(
            build_get_metric(10, MetricID.UPTIME),
            expected,
        )

    def test_all_metrics(self):
        for metric in MetricID:
            with self.subTest(metric=metric):
                packet = build_get_metric(10, metric)

                self.assertEqual(packet[1], PacketType.GET_METRIC)
                self.assertEqual(packet[2], 5)
                self.assertEqual(packet[7], metric)
                self.assertEqual(len(packet), 9)

    def test_get_metric_byte_order(self):
        packet = build_get_metric(
            0x12345678, MetricID.BATTERY_VOLTAGE
        )

        self.assertEqual(
            packet[3:7],
            bytes.fromhex("78 56 34 12"),
        )

    def test_invalid_metric(self):
        with self.assertRaises(ValueError):
            build_get_metric(10, 0xFF)

    def test_negative_correlation_id(self):
        with self.assertRaises(OverflowError):
            build_get_metric(-1, MetricID.UPTIME)

    def test_oversized_correlation_id(self):
        with self.assertRaises(OverflowError):
            build_get_metric(2**32, MetricID.UPTIME)


class TestPongResponse(unittest.TestCase):
    """Verify PONG response decoding and validation."""

    def test_decode_pong(self):
        packet = bytes.fromhex("7E 81 04 0A 00 00 00 8F")

        self.assertEqual(decode_pong(packet), 10)

    def test_pong_byte_order(self):
        packet = encode_packet(
            PacketType.PONG,
            bytes.fromhex("78 56 34 12"),
        )

        self.assertEqual(decode_pong(packet), 0x12345678)

    def test_unexpected_packet_type(self):
        packet = build_ping(10)

        with self.assertRaisesRegex(
            SatelliteProtocolError, "Invalid PONG response"
        ):
            decode_pong(packet)

    def test_invalid_pong_payload_length(self):
        packet = encode_packet(
            PacketType.PONG,
            bytes(3),
        )

        with self.assertRaisesRegex(
            SatelliteProtocolError, "Invalid PONG payload length"
        ):
            decode_pong(packet)

    def test_invalid_pong_checksum(self):
        packet = bytes.fromhex("7E 81 04 0A 00 00 00 FF")

        with self.assertRaisesRegex(
            SatelliteProtocolError, "Checksum mismatch"
        ):
            decode_pong(packet)

class TestMetricResponse(unittest.TestCase):
    """Verify metric response decoding and validation."""

    def test_temperature(self):
        packet = bytes.fromhex(
            "7E 82 09 0A 00 00 00 01 00 00 AC 41 83"
        )

        self.assertEqual(
            decode_metric_response(packet),
            (10, MetricID.OBC_TEMPERATURE, 21.5),
        )

    def test_battery_voltage(self):
        packet = bytes.fromhex(
            "7E 82 07 0A 00 00 00 02 D8 0E 7B"
        )

        self.assertEqual(
            decode_metric_response(packet),
            (10, MetricID.BATTERY_VOLTAGE, 3800),
        )

    def test_uptime(self):
        packet = bytes.fromhex(
            "7E 82 09 0A 00 00 00 03 10 0E 00 00 B6"
        )

        self.assertEqual(
            decode_metric_response(packet),
            (10, MetricID.UPTIME, 3600),
        )

    def test_reset_count(self):
        packet = bytes.fromhex(
            "7E 82 07 0A 00 00 00 04 02 00 99"
        )

        self.assertEqual(
            decode_metric_response(packet),
            (10, MetricID.RESET_COUNT, 2),
        )

    def test_unexpected_packet_type(self):
        packet = build_ping(10)

        with self.assertRaisesRegex(
            SatelliteProtocolError, "Invalid METRIC RESPONSE response"
        ):
            decode_metric_response(packet)

    def test_payload_too_short(self):
        packet = encode_packet(
            PacketType.METRIC_RESPONSE, bytes(4)
        )

        with self.assertRaisesRegex(
            SatelliteProtocolError, "Metric response payload too short"
        ):
            decode_metric_response(packet)

    def test_unknown_metric(self):
        payload = bytes.fromhex("0A 00 00 00 FF 00 00")
        packet = encode_packet(PacketType.METRIC_RESPONSE, payload)

        with self.assertRaisesRegex(
            SatelliteProtocolError, "Unknown metric identifier"
        ):
            decode_metric_response(packet)

    def test_invalid_metric_value_length(self):
        payload = bytes.fromhex("0A 00 00 00 02 FF")
        packet = encode_packet(PacketType.METRIC_RESPONSE, payload)

        with self.assertRaisesRegex(
            SatelliteProtocolError, "Invalid metric value length"
        ):
            decode_metric_response(packet)


class TestErrorResponse(unittest.TestCase):
    """Verify satellite error response decoding and validation."""

    def test_unknown_metric_error(self):
        packet = bytes.fromhex(
            "7E FF 05 0A 00 00 00 01 0F"
        )

        self.assertEqual(
            decode_error_response(packet),
            (10, ErrorCode.UNKNOWN_METRIC),
        )

    def test_bad_packet_error(self):
        packet = bytes.fromhex(
            "7E FF 05 0A 00 00 00 02 10"
        )

        self.assertEqual(
            decode_error_response(packet),
            (10, ErrorCode.BAD_PACKET),
        )

    def test_unattributed_error(self):
        packet = bytes.fromhex(
            "7E FF 05 00 00 00 00 02 06"
        )

        self.assertEqual(
            decode_error_response(packet),
            (0, ErrorCode.BAD_PACKET),
        )

    def test_invalid_response_type(self):
        packet = build_ping(10)

        with self.assertRaisesRegex(
            SatelliteProtocolError, "Invalid ERROR response"
        ):
            decode_error_response(packet)

    def test_invalid_payload_length(self):
        packet = encode_packet(PacketType.ERROR, bytes(4))

        with self.assertRaisesRegex(
            SatelliteProtocolError, "Invalid ERROR payload length"
        ):
            decode_error_response(packet)

    def test_unknown_error_code(self):
        payload = bytes.fromhex("0A 00 00 00 FF")
        packet = encode_packet(PacketType.ERROR, payload)

        with self.assertRaisesRegex(
            SatelliteProtocolError, "Unknown satellite error code"
        ):
            decode_error_response(packet)