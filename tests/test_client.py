import unittest
from unittest.mock import patch, Mock

from blackcoffeeclient.client import (
    IdentifierGenerator,
    MAX_IDENTIFIER, CommandClient, CommandExecutionError,
    CommandResult
)
from blackcoffeeclient.transport import (
    TCPTransport,
    TransportTimeoutError, TransportError
)

from blackcoffeeclient.ground_station import (
    GroundStationProtocolError,
    encode_frame, decode_frame
)
from blackcoffeeclient.messages import MessageKind

from blackcoffeeclient.satellite import (
    MetricID,
    ErrorCode,
    SatelliteProtocolError, build_get_metric, build_ping
)

class TestIdentifierGenerator(unittest.TestCase):
    """Verify identifier generation and wraparound."""

    def test_initial_identifier(self):
        generator = IdentifierGenerator(start=42)

        self.assertEqual(generator.next_id(), 42)

    def test_sequential_identifiers(self):
        generator = IdentifierGenerator(start=10)

        self.assertEqual(generator.next_id(), 10)
        self.assertEqual(generator.next_id(), 11)
        self.assertEqual(generator.next_id(), 12)

    def test_identifier_wraparound(self):
        generator = IdentifierGenerator(
            start=MAX_IDENTIFIER - 1
        )

        self.assertEqual(generator.next_id(), MAX_IDENTIFIER - 1)
        self.assertEqual(generator.next_id(), MAX_IDENTIFIER)
        self.assertEqual(generator.next_id(), 1)
        self.assertEqual(generator.next_id(), 2)

    def test_invalid_starting_identifier(self):
        for start in (0, -1, MAX_IDENTIFIER + 1):
            with self.subTest(start=start):
                with self.assertRaisesRegex(
                    ValueError, "Invalid starting identifier"
                ):
                    IdentifierGenerator(start=start)

    @patch("blackcoffeeclient.client.secrets.randbelow")
    def test_random_initialization(self, mock_random):
        mock_random.return_value = 100

        generator = IdentifierGenerator()

        self.assertEqual(generator.next_id(), 101)
        mock_random.assert_called_once_with(MAX_IDENTIFIER)

    def test_independent_generators(self):
        sequence = IdentifierGenerator(start=10)
        correlation = IdentifierGenerator(start=100)

        self.assertEqual(sequence.next_id(), 10)
        self.assertEqual(sequence.next_id(), 11)
        self.assertEqual(correlation.next_id(), 100)
        self.assertEqual(sequence.next_id(), 12)


class TestAckMatching(unittest.TestCase):
    """Verify acknowledgement matching and timeout handling."""

    def setUp(self):
        self.transport = Mock(spec=TCPTransport)
        self.client = CommandClient(self.transport)

    def test_matching_ack(self):
        frame = encode_frame(42, 1000, b"")
        self.transport.receive_ack.return_value = frame

        ack = self.client._wait_for_ack(42)

        self.assertEqual(ack.sequence, 42)
        self.assertEqual(self.client.unmatched_ack_count, 0)

    def test_unmatched_ack(self):
        self.transport.receive_ack.side_effect = [
            encode_frame(41, 1000, b""),
            encode_frame(42, 1100, b""),
        ]

        ack = self.client._wait_for_ack(42)

        self.assertEqual(ack.sequence, 42)
        self.assertEqual(self.client.unmatched_ack_count, 1)
        self.assertEqual(self.transport.receive_ack.call_count, 2)

    def test_ack_timeout(self):
        self.transport.receive_ack.side_effect = TransportTimeoutError(
            "ACK receive timeout on port 5002"
        )

        with self.assertRaisesRegex(
            TransportTimeoutError, "ACK receive timeout"
        ):
            self.client._wait_for_ack(42)

    def test_ack_deadline_exceeded(self):
        self.transport.receive_ack.return_value = encode_frame(
            41, 1000, b""
        )

        with patch(
            "blackcoffeeclient.client.time.monotonic",
            side_effect=[0.0, 0.0, 1.1],
        ):
            with self.assertRaisesRegex(
                TransportTimeoutError,
                "Matching ACK not received",
            ):
                self.client._wait_for_ack(42, timeout=1.0)

        self.assertEqual(self.client.unmatched_ack_count, 1)
        self.transport.disconnect.assert_called_once()

    def test_invalid_ack_payload(self):
        self.transport.receive_ack.return_value = encode_frame(
            42, 1000, b"\x01"
        )

        with self.assertRaisesRegex(
            GroundStationProtocolError,
            "ACK payload must be empty",
        ):
            self.client._wait_for_ack(42)


class TestResponseMatching(unittest.TestCase):
    """Verify response matching, filtering and failure handling."""

    def setUp(self):
        self.transport = Mock(spec=TCPTransport)
        self.client = CommandClient(self.transport)

        self.pong = bytes.fromhex(
            "7E 81 04 0A 00 00 00 8F"
        )

        self.metric = bytes.fromhex(
            "7E 82 07 0A 00 00 00 02 D8 0E 7B"
        )

        self.unrecognized = bytes.fromhex(
            "7E 90 04 4A 01 00 00 DF"
        )

    def test_matching_pong(self):
        self.transport.receive_response.return_value = encode_frame(
            1, 1000, self.pong
        )

        message = self.client._wait_for_response(10)

        self.assertEqual(message.kind, MessageKind.PONG)
        self.assertEqual(message.correlation_id, 10)
        self.assertEqual(self.client.message_history.total_recorded, 0)

    def test_matching_metric(self):
        self.transport.receive_response.return_value = encode_frame(
            1, 1000, self.metric
        )

        message = self.client._wait_for_response(
            10, MetricID.BATTERY_VOLTAGE
        )

        self.assertEqual(message.kind, MessageKind.METRIC_RESPONSE)
        self.assertEqual(message.metric_id, MetricID.BATTERY_VOLTAGE)
        self.assertEqual(message.value, 3800)

    def test_unrecognized_message_before_pong(self):
        self.transport.receive_response.side_effect = [
            encode_frame(1, 1000, self.unrecognized),
            encode_frame(2, 2000, self.pong),
        ]

        message = self.client._wait_for_response(10)

        self.assertEqual(message.kind, MessageKind.PONG)
        self.assertEqual(
            self.client.message_history.count(MessageKind.UNRECOGNIZED),
            1,
        )
        self.assertEqual(
            self.client.message_history.messages[0].frame.payload,
            self.unrecognized,
        )

    def test_unmatched_correlation_id(self):
        stale_pong = bytes.fromhex("7E 81 04 09 00 00 00 8E")

        self.transport.receive_response.side_effect = [
            encode_frame(1, 1000, stale_pong),
            encode_frame(2, 2000, self.pong),
        ]

        message = self.client._wait_for_response(10)

        self.assertEqual(message.correlation_id, 10)
        self.assertEqual(self.client.message_history.total_recorded, 1)
        self.assertEqual(
            self.client.message_history.messages[0].correlation_id,
            9,
        )

    def test_unattributed_error(self):
        error = bytes.fromhex("7E FF 05 00 00 00 00 02 06")

        self.transport.receive_response.side_effect = [
            encode_frame(1, 1000, error),
            encode_frame(2, 2000, self.pong),
        ]

        message = self.client._wait_for_response(10)

        self.assertEqual(message.kind, MessageKind.PONG)
        self.assertEqual(
            self.client.message_history.count(MessageKind.ERROR),
            1,
        )

    def test_matching_error_response(self):
        error = bytes.fromhex("7E FF 05 0A 00 00 00 01 0F")

        self.transport.receive_response.return_value = encode_frame(
            1, 1000, error
        )

        message = self.client._wait_for_response(
            10, MetricID.BATTERY_VOLTAGE
        )

        self.assertEqual(message.kind, MessageKind.ERROR)
        self.assertEqual(message.error_code, ErrorCode.UNKNOWN_METRIC)

    def test_unexpected_response_type(self):
        self.transport.receive_response.return_value = encode_frame(
            1, 1000, self.pong
        )

        with self.assertRaisesRegex(
            SatelliteProtocolError,
            "Unexpected response type for active command",
        ):
            self.client._wait_for_response(
                10, MetricID.BATTERY_VOLTAGE
            )

        self.assertEqual(self.client.message_history.total_recorded, 1)

    def test_incorrect_metric(self):
        self.transport.receive_response.return_value = encode_frame(
            1, 1000, self.metric
        )

        with self.assertRaisesRegex(
            SatelliteProtocolError,
            "Response metric does not match requested metric",
        ):
            self.client._wait_for_response(10, MetricID.UPTIME)

        self.assertEqual(self.client.message_history.total_recorded, 1)

    def test_invalid_checksum(self):
        packet = bytes.fromhex("7E 81 04 0A 00 00 00 FF")

        self.transport.receive_response.return_value = encode_frame(
            1, 1000, packet
        )

        with self.assertRaisesRegex(
            SatelliteProtocolError, "Checksum mismatch"
        ):
            self.client._wait_for_response(10)

    def test_response_timeout(self):
        self.transport.receive_response.side_effect = (
            TransportTimeoutError(
                "Response receive timeout on port 5003"
            )
        )

        with self.assertRaisesRegex(
            TransportTimeoutError, "Response receive timeout"
        ):
            self.client._wait_for_response(10)

    def test_response_deadline_exceeded(self):
        self.transport.receive_response.return_value = encode_frame(
            1, 1000, self.unrecognized
        )

        with patch(
            "blackcoffeeclient.client.time.monotonic",
            side_effect=[0.0, 0.0, 1.1],
        ):
            with self.assertRaisesRegex(
                TransportTimeoutError,
                "Matching response not received",
            ):
                self.client._wait_for_response(10, timeout=1.0)

        self.assertEqual(self.client.message_history.total_recorded, 1)
        self.transport.disconnect.assert_called_once()

class TestCommandExecution(unittest.TestCase):
    """Verify complete command execution and failure reporting."""

    def setUp(self):
        self.transport = Mock(spec=TCPTransport)
        self.client = CommandClient(self.transport)

        self.client.sequence_generator = IdentifierGenerator(start=42)
        self.client.correlation_generator = IdentifierGenerator(start=10)

        self.transport.receive_ack.return_value = encode_frame(
            42, 1000, b""
        )

        self.pong = bytes.fromhex("7E 81 04 0A 00 00 00 8F")

        self.metric = bytes.fromhex(
            "7E 82 07 0A 00 00 00 02 D8 0E 7B"
        )

    def test_successful_ping(self):
        self.transport.receive_response.return_value = encode_frame(
            1, 1500, self.pong
        )

        result = self.client.ping()

        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.success)
        self.assertEqual(result.sequence, 42)
        self.assertEqual(result.correlation_id, 10)
        self.assertEqual(result.response.kind, MessageKind.PONG)

        self.transport.send_command.assert_called_once()
        self.transport.disconnect.assert_not_called()

    def test_successful_get_metric(self):
        self.transport.receive_response.return_value = encode_frame(
            1, 1500, self.metric
        )

        result = self.client.get_metric(MetricID.BATTERY_VOLTAGE)

        self.assertTrue(result.success)
        self.assertEqual(result.response.value, 3800)
        self.assertEqual(
            result.response.metric_id, MetricID.BATTERY_VOLTAGE
        )

        self.transport.disconnect.assert_not_called()

    def test_transmitted_ping_frame(self):
        self.transport.receive_response.return_value = encode_frame(
            1, 1500, self.pong
        )

        self.client.ping()

        transmitted = self.transport.send_command.call_args.args[0]
        frame = decode_frame(transmitted)

        self.assertEqual(frame.sequence, 42)
        self.assertEqual(frame.payload, build_ping(10))

    def test_transmitted_metric_frame(self):
        self.transport.receive_response.return_value = encode_frame(
            1, 1500, self.metric
        )

        self.client.get_metric(MetricID.BATTERY_VOLTAGE)

        transmitted = self.transport.send_command.call_args.args[0]
        frame = decode_frame(transmitted)

        self.assertEqual(frame.sequence, 42)
        self.assertEqual(
            frame.payload,
            build_get_metric(10, MetricID.BATTERY_VOLTAGE),
        )
    def test_satellite_reported_error(self):
        error = bytes.fromhex("7E FF 05 0A 00 00 00 01 0F")

        self.transport.receive_response.return_value = encode_frame(
            1, 1500, error
        )

        result = self.client.get_metric(MetricID.BATTERY_VOLTAGE)

        self.assertFalse(result.success)
        self.assertEqual(result.response.kind, MessageKind.ERROR)
        self.assertEqual(
            result.response.error_code, ErrorCode.UNKNOWN_METRIC
        )

        self.transport.disconnect.assert_not_called()

    def test_transmission_failure(self):
        self.transport.send_command.side_effect = TransportError(
            "Command transmission failed"
        )

        with self.assertRaises(CommandExecutionError) as context:
            self.client.ping()

        self.assertEqual(
            context.exception.stage, "Command transmission"
        )
        self.assertIsNone(context.exception.ack)

        self.transport.receive_ack.assert_not_called()
        self.transport.receive_response.assert_not_called()
        self.transport.disconnect.assert_called_once()

    def test_ack_failure(self):
        self.transport.receive_ack.side_effect = TransportTimeoutError(
            "ACK receive timeout on port 5002"
        )

        with self.assertRaises(CommandExecutionError) as context:
            self.client.ping()

        self.assertEqual(context.exception.stage, "ACK reception")
        self.assertIsNone(context.exception.ack)

        self.transport.receive_response.assert_not_called()
        self.transport.disconnect.assert_called_once()

    def test_response_failure(self):
        self.transport.receive_response.side_effect = (
            TransportTimeoutError(
                "Response receive timeout on port 5003"
            )
        )

        with self.assertRaises(CommandExecutionError) as context:
            self.client.ping()

        self.assertEqual(
            context.exception.stage, "Response reception"
        )
        self.assertIsNotNone(context.exception.ack)
        self.assertEqual(context.exception.ack.sequence, 42)

        self.transport.disconnect.assert_called_once()

    def test_invalid_response_checksum(self):
        packet = bytes.fromhex("7E 81 04 0A 00 00 00 FF")

        self.transport.receive_response.return_value = encode_frame(
            1, 1500, packet
        )

        with self.assertRaises(CommandExecutionError) as context:
            self.client.ping()

        self.assertEqual(
            context.exception.stage, "Response reception"
        )
        self.assertIn("Checksum mismatch", str(context.exception))

        self.transport.disconnect.assert_called_once()

    def test_command_timing(self):
        self.transport.receive_response.return_value = encode_frame(
            1, 1500, self.pong
        )

        result = self.client.ping()

        self.assertGreaterEqual(result.ack_elapsed_ms, 0)
        self.assertGreaterEqual(
            result.total_elapsed_ms, result.ack_elapsed_ms
        )


    def test_invalid_response_crc(self):
        frame = bytearray(
            encode_frame(1, 1500, self.pong)
        )
        frame[-1] ^= 0x01

        self.transport.receive_response.return_value = bytes(frame)

        with self.assertRaises(CommandExecutionError) as context:
            self.client.ping()

        self.assertEqual(
            context.exception.stage, "Response reception"
        )
        self.assertIn("CRC32 mismatch", str(context.exception))
        self.assertIsNotNone(context.exception.ack)
        self.assertEqual(context.exception.ack.sequence, 42)

        self.transport.disconnect.assert_called_once()
