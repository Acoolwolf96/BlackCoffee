"""TCP connection management and frame transmission"""
import socket
import struct
import time
from blackcoffeeclient.ground_station import (
MAGIC, VERSION, HEADER_FORMAT, HEADER_SIZE,
CRC_SIZE, MAX_PAYLOAD_SIZE, GroundStationProtocolError
)


# TCP communication channels.
COMMAND_PORT = 5001
ACK_PORT = 5002
RESPONSE_PORT = 5003

# Default connection settings
DEFAULT_HOST = "127.0.0.1"
CONNECTION_TIMEOUT = 3.0
ACK_TIMEOUT = 1.0
RESPONSE_TIMEOUT = 3.0


class TransportError(ConnectionError):
    """Indicates a TCP communication failure."""


class TransportTimeoutError(TransportError):
    """Indicates a TCP communication timeout."""

class TCPTransport:
    """Manages the three TCP communication channels"""

    def __init__(
        self,
        host: str = DEFAULT_HOST,
        command_port: int = COMMAND_PORT,
        ack_port: int = ACK_PORT,
        response_port: int = RESPONSE_PORT,
        connection_timeout: float = CONNECTION_TIMEOUT,
    ):
        self.host = host
        self.command_port = command_port
        self.ack_port = ack_port
        self.response_port = response_port
        self.connection_timeout = connection_timeout

        self.command_socket: socket.socket | None = None
        self.ack_socket: socket.socket | None = None
        self.response_socket: socket.socket | None = None


    def _connect_socket(
        self, port: int, channel: str
    )->socket.socket:
        """Establish a TCP connection for the specified channel"""
        try:
            return socket.create_connection(
                (self.host, port),
                timeout=self.connection_timeout,
            )
        except TimeoutError as exc:
            raise TransportTimeoutError(
                f"{channel} connection timeout on port {port}"
            )from exc
        except OSError as exc:
            raise TransportError(
                f"{channel} connection failed on port {port}: {exc}"
            ) from exc

    @property
    def connected(self) -> bool:
        """Indicate whether all three sockets are established"""

        return all(
            sock is not None
            for sock in (
                self.command_socket,
                self.ack_socket,
                self.response_socket,
            )
        )

    def connect(self) -> None:
        """Establish all three TCP connections."""
        if self.connected:
            return

        try:
            self.command_socket = self._connect_socket(
                self.command_port, "Command"
            )
            self.ack_socket = self._connect_socket(
                self.ack_port, "ACK"
            )
            self.response_socket = self._connect_socket(
                self.response_port, "Response"
            )
        except TransportError:
            self.disconnect()
            raise

    def disconnect(self) -> None:
        """Close all TCP connection and reset their state."""
        for attribute in (
            "command_socket",
            "ack_socket",
            "response_socket"
        ):
            sock = getattr(self, attribute)

            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
                finally:
                    setattr(self, attribute, None)


    def send_command(self, frame: bytes)-> None:
        """Transmit a complete command frame."""
        if not self.connected:
            raise TransportError("Transport is not connected")

        try:
            self.command_socket.sendall(frame)

        except TimeoutError as exc:
            self.disconnect()
            raise TransportTimeoutError(
                f"Command transmission timeout on port {self.command_port}"
            ) from exc

        except OSError as exc:
            self.disconnect()
            raise TransportError(
                f"Command transmission failed on port {self.command_port}: {exc}"
            ) from exc

    def _recv_exact(
        self, sock: socket.socket, size: int, deadline: float
    ) -> bytes:
        """receive exactly the requested number of bytes."""
        data = bytearray()

        while len(data) < size:
            remaining = deadline - time.monotonic()

            if remaining <= 0:
                raise TimeoutError("Receive deadline exceeded")

            sock.settimeout(remaining)
            chunk = sock.recv(size - len(data))

            if not  chunk:
                raise ConnectionError("Remote connection closed")

            data.extend(chunk)

        return bytes(data)

    def _receive_frame(
        self,
        sock: socket.socket | None,
        timeout: float,
        channel: str,
        port: int,
    ) -> bytes:
        """Receive a complete frame within the specified timeout"""
        if not self.connected or sock is None:
            raise TransportError("Transport is not connected")

        deadline = time.monotonic() + timeout

        try:
            header = self._recv_exact(
                sock, HEADER_SIZE, deadline
            )

            magic, version, _, _, payload_length = struct.unpack(
                HEADER_FORMAT, header
            )

            #validate the header before reading the remaining bytes
            if magic != MAGIC:
                raise GroundStationProtocolError("Invalid magic bytes")

            if version != VERSION:
                raise GroundStationProtocolError("Invalid protocol version")

            if payload_length > MAX_PAYLOAD_SIZE:
                raise GroundStationProtocolError(
                    "Payload exceeds max payload size"
                )

            body = self._recv_exact(
                sock, payload_length + CRC_SIZE, deadline
            )

            return header + body

        except TimeoutError as exc:
            self.disconnect()
            raise TransportTimeoutError(
                f"{channel} receive timeout on port {port}"
            ) from exc

        except OSError as exc:
            self.disconnect()
            raise TransportError(
                f"{channel} receive failed on port {port}: {exc}"
            ) from exc

        except GroundStationProtocolError:
            self.disconnect()
            raise

    def receive_ack(self, timeout: float = ACK_TIMEOUT ) -> bytes:
        """Receive a complete frame from the ACK channel"""
        return self._receive_frame(
            self.ack_socket,
            timeout,
            "ACK",
            self.ack_port,
        )

    def receive_response(self, timeout: float = RESPONSE_TIMEOUT ) -> bytes:
        """Receive a complete frame from the response channel"""
        return self._receive_frame(
            self.response_socket,
            timeout,
            "Response",
            self.response_port,
        )