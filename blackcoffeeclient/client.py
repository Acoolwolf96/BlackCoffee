"""Command execution and communication management"""

import time
import secrets
from dataclasses import dataclass

from blackcoffeeclient.transport import (
    TransportTimeoutError, TCPTransport, ACK_TIMEOUT, RESPONSE_TIMEOUT, TransportError
)

from blackcoffeeclient.ground_station import (
    GroundStationFrame, decode_ack, decode_response_frame,
    GroundStationProtocolError, build_command_frame
)

from blackcoffeeclient.messages import(
MessageHistory, MessageKind, ReceivedMessage, classify_message
)

from blackcoffeeclient.satellite import (
    MetricID,
    SatelliteProtocolError,
    build_get_metric,
    build_ping
)

MAX_IDENTIFIER = 0xFFFFFFFF


class IdentifierGenerator:
    """Generate sequential identifiers from a random starting point."""

    def __init__(self, start: int | None = None):
        if start is None:
            start = secrets.randbelow(MAX_IDENTIFIER) + 1

        if not 1 <= start <= MAX_IDENTIFIER:
            raise ValueError("Invalid starting identifier")

        self._next_id = start

    def next_id(self) -> int:
        """Return the next identifier"""
        identifier = self._next_id

        if identifier == MAX_IDENTIFIER:
            self._next_id = 1
        else:
            self._next_id += 1

        return identifier


@dataclass(frozen=True)
class CommandResult:
    """Represent the outcome of a completed command exchange"""

    sequence: int
    correlation_id: int
    ack: GroundStationFrame
    response: ReceivedMessage
    ack_elapsed_ms: float
    total_elapsed_ms: float

    @property
    def success(self) -> bool:
        """Indicate if the command was successful"""
        return self.response.kind in (
            MessageKind.PONG,
            MessageKind.METRIC_RESPONSE,
        )

class CommandExecutionError(RuntimeError):
    """Indicate a failure during command execution"""

    def __init__(
        self,
        stage: str,
        reason: str,
        ack: GroundStationFrame | None = None,
    ):
        self.stage = stage
        self.ack = ack

        super().__init__(f"{stage}: {reason}")


class CommandClient:
    """Coordinates command execution and response handling"""

    def __init__(self, transport: TCPTransport):
        self.transport = transport
        self.sequence_generator = IdentifierGenerator()
        self.correlation_generator = IdentifierGenerator()
        self.message_history = MessageHistory()

        self.unmatched_ack_count = 0


    def _wait_for_ack(
        self, sequence: int, timeout: float = ACK_TIMEOUT
    ) -> GroundStationFrame:
        """Wait for an ACK matching the transmitted command"""

        deadline = time.monotonic() + timeout

        while True:
            remaining = deadline - time.monotonic()

            if remaining <= 0:
                self.transport.disconnect()
                raise TransportTimeoutError(
                    f"Matching ACK not received for sequence {sequence}"
                )

            ack = decode_ack(
                self.transport.receive_ack(timeout=remaining)
            )

            if ack.sequence == sequence:
                return ack

            self.unmatched_ack_count += 1


    def _wait_for_response(
        self,
        correlation_id: int,
        metric_id: MetricID | None = None,
        timeout: float = RESPONSE_TIMEOUT
    ) -> ReceivedMessage:
        """Wait for a response matching the active command"""
        deadline = time.monotonic() + timeout

        expected_kind = (
            MessageKind.PONG
            if metric_id is None
            else MessageKind.METRIC_RESPONSE
        )

        while True:
            remaining = deadline - time.monotonic()

            if remaining <= 0:
                self.transport.disconnect()
                raise TransportTimeoutError(
                    f"Matching response not received for correlation ID {correlation_id}"
                )

            frame = decode_response_frame(
                self.transport.receive_response(timeout=remaining)
            )

            message = classify_message(frame)

            #Preserve messages unrelated to the active command

            if message.correlation_id != correlation_id:
                self.message_history.record(message)
                continue

            if message.kind == MessageKind.ERROR:
                return message

            if message.kind != expected_kind:
                self.message_history.record(message)
                raise SatelliteProtocolError(
                    "Unexpected response type for active command"
                )

            if message.metric_id != metric_id:
                self.message_history.record(message)
                raise SatelliteProtocolError(
                    "Response metric does not match requested metric"
                )

            return message


    def _execute(
        self, metric_id: MetricID | None = None
    ) -> CommandResult:
        """Execute a command and return its validated outcome"""
        sequence = self.sequence_generator.next_id()
        correlation_id = self.correlation_generator.next_id()

        if metric_id is None:
            packet = build_ping(correlation_id)
        else:
            packet = build_get_metric(correlation_id, metric_id)

        frame = build_command_frame(sequence, packet)

        ack = None
        stage = "Command transmission"
        started = time.monotonic()

        try:
            self.transport.send_command(frame)

            stage = "ACK reception"
            ack = self._wait_for_ack(sequence)
            ack_elapsed_ms = (time.monotonic() - started) * 1000

            stage = "Response reception"
            response = self._wait_for_response(correlation_id, metric_id)

            total_elapsed_ms = (time.monotonic() - started) * 1000

        except(
            TransportError,
            SatelliteProtocolError,
            GroundStationProtocolError
        ) as exc:
            self.transport.disconnect()
            raise CommandExecutionError(
                stage, str(exc), ack
            ) from exc

        return CommandResult(
            sequence = sequence,
            correlation_id = correlation_id,
            ack = ack,
            response = response,
            ack_elapsed_ms= ack_elapsed_ms,
            total_elapsed_ms = total_elapsed_ms,
        )

    def ping(self) -> CommandResult:
        """Execute a PING command"""
        return self._execute()

    def get_metric(self, metric_id: MetricID) -> CommandResult:
        """Retrieve the requested satellite metric"""
        return self._execute(MetricID(metric_id))