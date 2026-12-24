"""Incoming message classification and management"""


from enum import Enum
from dataclasses import dataclass
from collections import Counter, deque


from blackcoffeeclient.ground_station import GroundStationFrame
from blackcoffeeclient.satellite import (
PacketType,
MetricID,
ErrorCode,
decode_packet,
decode_pong,
decode_error_response,
decode_metric_response
)

DEFAULT_HISTORY_CAPACITY = 1000

class MessageKind(Enum):
    """supported classification of incoming messages"""

    PONG = "PONG"
    METRIC_RESPONSE = "Metric response"
    ERROR = "Satellite error"
    UNRECOGNIZED = "Unrecognized message"


@dataclass(frozen=True)
class ReceivedMessage:
    """Represents a classified incoming message"""

    frame: GroundStationFrame
    kind: MessageKind
    packet_type: int
    correlation_id: int | None = None
    metric_id: MetricID | None = None
    value: int | float | None = None
    error_code: ErrorCode | None = None


def classify_message(frame: GroundStationFrame) -> ReceivedMessage:
    """Validate and classify an incoming satellite message"""
    packet_type, _, = decode_packet(frame.payload)

    if packet_type == PacketType.PONG:
        return ReceivedMessage(
            frame=frame,
            kind=MessageKind.PONG,
            packet_type=packet_type,
            correlation_id=decode_pong(frame.payload),
        )

    if packet_type == PacketType.METRIC_RESPONSE:
        correlation_id, metric_id, value = decode_metric_response(frame.payload)
        return ReceivedMessage(
            frame=frame,
            kind=MessageKind.METRIC_RESPONSE,
            packet_type=packet_type,
            correlation_id=correlation_id,
            metric_id=metric_id,
            value=value,
        )

    if packet_type == PacketType.ERROR:
        correlation_id, error_code = decode_error_response(frame.payload)
        return ReceivedMessage(
            frame=frame,
            kind=MessageKind.ERROR,
            packet_type=packet_type,
            correlation_id=correlation_id,
            error_code=error_code,
        )
    return ReceivedMessage(
        frame=frame,
        kind=MessageKind.UNRECOGNIZED,
        packet_type=packet_type,
    )

class MessageHistory:
    """Retains incoming messages and tracks message statistics"""

    def __init__(self, capacity: int = DEFAULT_HISTORY_CAPACITY):
        if capacity <= 0:
            raise ValueError("Message history capacity must be positive")

        self.capacity = capacity
        self._messages: deque[ReceivedMessage] = deque(maxlen=capacity)
        self._counts: Counter[MessageKind] = Counter()

        self.total_recorded = 0
        self.evicted_count = 0


    def record(self, message: ReceivedMessage) -> None:
        """Store a message and update lifetime statistics."""
        if len(self._messages) == self.capacity:
            self.evicted_count += 1

        self._messages.append(message)
        self._counts[message.kind] += 1
        self.total_recorded += 1

    @property
    def messages(self) -> tuple[ReceivedMessage, ...]:
        """Return a snapshot of retained messages"""
        return  tuple(self._messages)

    def count(self, kind: MessageKind) -> int:
        """Return the lifetime count for a message classification"""
        return self._counts[kind]