import unittest
from unittest.mock import Mock, patch, call

from blackcoffeeclient.ground_station import (
GroundStationProtocolError, encode_frame,
)

from blackcoffeeclient.transport import (
TCPTransport, TransportTimeoutError, TransportError
)


class TestConnectionManagement(unittest.TestCase):
    """Verify TCP connection management and failure handling."""

    def setUp(self):
        self.transport = TCPTransport()

    def tearDown(self):
        self.transport.disconnect()

    def test_initial_state(self):
        self.assertFalse(self.transport.connected)

    @patch("blackcoffeeclient.transport.socket.create_connection")
    def test_successful_connection(self, mock_connect):
        self.transport.connect()

        self.assertTrue(self.transport.connected)
        self.assertEqual(mock_connect.call_count, 3)

        mock_connect.assert_has_calls(
            [
            call(("127.0.0.1", 5001), timeout=3.0),
            call(("127.0.0.1", 5002), timeout=3.0),
            call(("127.0.0.1", 5003), timeout=3.0),
            ],
            any_order=True,

        )

    @patch("blackcoffeeclient.transport.socket.create_connection")
    def test_connection_refused(self, mock_connect):
        mock_connect.side_effect = ConnectionRefusedError()

        with self.assertRaisesRegex(
            TransportError, "Command connection failed"
        ):
            self.transport.connect()

        self.assertFalse(self.transport.connected)

    @patch("blackcoffeeclient.transport.socket.create_connection")
    def test_connection_timeout(self, mock_connect):
        mock_connect.side_effect = TimeoutError()

        with self.assertRaisesRegex(
            TransportTimeoutError, "Command connection timeout"
        ):
            self.transport.connect()

        self.assertFalse(self.transport.connected)

    @patch("blackcoffeeclient.transport.socket.create_connection")
    def test_partial_connection_failure(self, mock_connect):
        command_socket = Mock()

        mock_connect.side_effect = [
            command_socket,
            ConnectionRefusedError(),
        ]

        with self.assertRaisesRegex(
            TransportError, "ACK connection failed"
        ):
            self.transport.connect()

        command_socket.close.assert_called_once()
        self.assertFalse(self.transport.connected)

    @patch("blackcoffeeclient.transport.socket.create_connection")
    def test_connect_when_already_connected(self, mock_connect):
        self.transport.connect()
        self.transport.connect()

        self.assertEqual(mock_connect.call_count, 3)

class TestDisconnection(unittest.TestCase):
    """Verify socket cleanup and connection state reset."""

    def setUp(self):
        self.transport = TCPTransport()

        self.command_socket = Mock()
        self.ack_socket = Mock()
        self.response_socket = Mock()

        self.transport.command_socket = self.command_socket
        self.transport.ack_socket = self.ack_socket
        self.transport.response_socket = self.response_socket

    def test_disconnect(self):
        self.transport.disconnect()

        self.command_socket.close.assert_called_once()
        self.ack_socket.close.assert_called_once()
        self.response_socket.close.assert_called_once()

        self.assertIsNone(self.transport.command_socket)
        self.assertIsNone(self.transport.ack_socket)
        self.assertIsNone(self.transport.response_socket)

        self.assertFalse(self.transport.connected)

    def test_repeated_disconnect(self):
        self.transport.disconnect()
        self.transport.disconnect()

        self.command_socket.close.assert_called_once()
        self.ack_socket.close.assert_called_once()
        self.response_socket.close.assert_called_once()

    def test_socket_close_failure(self):
        self.command_socket.close.side_effect = OSError()

        self.transport.disconnect()

        self.ack_socket.close.assert_called_once()
        self.response_socket.close.assert_called_once()

        self.assertIsNone(self.transport.command_socket)
        self.assertFalse(self.transport.connected)


class TestCommandTransmission(unittest.TestCase):
    """Verify command transmission and failure handling."""

    def setUp(self):
        self.transport = TCPTransport()

        self.command_socket = Mock()
        self.transport.command_socket = self.command_socket
        self.transport.ack_socket = Mock()
        self.transport.response_socket = Mock()

        self.frame = bytes.fromhex("01 02 03 04")

    def tearDown(self):
        self.transport.disconnect()

    def test_send_command(self):
        self.transport.send_command(self.frame)

        self.command_socket.sendall.assert_called_once_with(
            self.frame
        )

    def test_send_when_disconnected(self):
        self.transport.disconnect()

        with self.assertRaisesRegex(
            TransportError, "Transport is not connected"
        ):
            self.transport.send_command(self.frame)

        self.command_socket.sendall.assert_not_called()

    def test_transmission_timeout(self):
        self.command_socket.sendall.side_effect = TimeoutError()

        with self.assertRaisesRegex(
            TransportTimeoutError, "Command transmission timeout"
        ):
            self.transport.send_command(self.frame)

        self.assertFalse(self.transport.connected)

    def test_transmission_failure(self):
        self.command_socket.sendall.side_effect = BrokenPipeError()

        with self.assertRaisesRegex(
            TransportError, "Command transmission failed"
        ):
            self.transport.send_command(self.frame)

        self.assertFalse(self.transport.connected)

class TestFrameReception(unittest.TestCase):
    """Verify TCP frame reception and stream handling."""

    def setUp(self):
        self.transport = TCPTransport()

        self.ack_socket = Mock()
        self.response_socket = Mock()

        self.transport.command_socket = Mock()
        self.transport.ack_socket = self.ack_socket
        self.transport.response_socket = self.response_socket

    def tearDown(self):
        self.transport.disconnect()

    def test_receive_ack(self):
        frame = encode_frame(42, 1000, b"")

        self.ack_socket.recv.side_effect = [
            frame[:17],
            frame[17:],
        ]

        self.assertEqual(self.transport.receive_ack(), frame)

    def test_fragmented_response(self):
        packet = bytes.fromhex("7E 81 04 0A 00 00 00 8F")
        frame = encode_frame(1, 1500, packet)

        self.response_socket.recv.side_effect = [
            frame[:5],
            frame[5:13],
            frame[13:17],
            frame[17:22],
            frame[22:],
        ]

        self.assertEqual(
            self.transport.receive_response(), frame
        )

        self.assertEqual(
            self.response_socket.recv.call_args_list,
            [call(17), call(12), call(4), call(12), call(7)],
        )

    def test_consecutive_frames(self):
        first = encode_frame(42, 1000, b"")
        second = encode_frame(43, 2000, b"")

        self.ack_socket.recv.side_effect = [
            first[:17],
            first[17:],
            second[:17],
            second[17:],
        ]

        self.assertEqual(self.transport.receive_ack(), first)
        self.assertEqual(self.transport.receive_ack(), second)

        self.assertEqual(
            self.ack_socket.recv.call_args_list,
            [call(17),call(4),call(17),call(4)],
        )

    def test_receive_when_disconnected(self):
        self.transport.disconnect()

        with self.assertRaisesRegex(
            TransportError, "Transport is not connected"
        ):
            self.transport.receive_ack()

        self.ack_socket.recv.assert_not_called()

    def test_invalid_magic(self):
        header = bytearray(encode_frame(42, 0, b"")[:17])
        header[0] = 0x00

        self.ack_socket.recv.return_value = bytes(header)

        with self.assertRaisesRegex(
            GroundStationProtocolError, "Invalid magic bytes"
        ):
            self.transport.receive_ack()

        self.assertFalse(self.transport.connected)

    def test_invalid_version(self):
        header = bytearray(encode_frame(42, 0, b"")[:17])
        header[2] = 0x02

        self.ack_socket.recv.return_value = bytes(header)

        with self.assertRaisesRegex(
            GroundStationProtocolError, "Invalid protocol version"
        ):
            self.transport.receive_ack()

        self.assertFalse(self.transport.connected)

    def test_oversized_payload(self):
        header = bytearray(encode_frame(42, 0, b"")[:17])
        header[15:17] = bytes.fromhex("01 01")

        self.ack_socket.recv.return_value = bytes(header)

        with self.assertRaisesRegex(
            GroundStationProtocolError,
            "Payload exceeds max payload size",
        ):
            self.transport.receive_ack()

        self.assertFalse(self.transport.connected)
        self.ack_socket.recv.assert_called_once_with(17)


    def test_receive_timeout(self):
        self.ack_socket.recv.side_effect = TimeoutError()

        with self.assertRaisesRegex(
            TransportTimeoutError, "ACK receive timeout on port 5002"
        ):
            self.transport.receive_ack()

        self.assertFalse(self.transport.connected)

    def test_receive_deadline(self):
        frame = encode_frame(42, 0, b"")
        self.ack_socket.recv.return_value = frame[:5]

        with patch(
            "blackcoffeeclient.transport.time.monotonic",
            side_effect=[0.0, 0.0, 1.1],
        ):
            with self.assertRaisesRegex(
                TransportTimeoutError, "ACK receive timeout"
            ):
                self.transport.receive_ack(timeout=1.0)

        self.assertFalse(self.transport.connected)
        self.ack_socket.recv.assert_called_once_with(17)

    def test_remote_connection_closed(self):
        self.response_socket.recv.return_value = b""

        with self.assertRaisesRegex(
            TransportError, "Remote connection closed"
        ):
            self.transport.receive_response()

        self.assertFalse(self.transport.connected)

    def test_receive_failure(self):
        self.response_socket.recv.side_effect = ConnectionResetError()

        with self.assertRaisesRegex(
            TransportError, "Response receive failed on port 5003"
        ):
            self.transport.receive_response()

        self.assertFalse(self.transport.connected)