"""Satellite protocol encoding, decoding and validation."""

import struct
from enum import IntEnum


# Frame structure
SYNC_BYTE = 0x7E
HEADER_SIZE = 3
CHECKSUM_SIZE = 1
FRAME_OVERHEAD = HEADER_SIZE + CHECKSUM_SIZE
MAX_PAYLOAD_SIZE = 255

# Correlation ID
CORRELATION_ID_SIZE = 4
CORRELATION_ID_NONE = 0


class PacketType(IntEnum):
    """Satellite commands and response types."""
    PING = 0x01
    GET_METRIC = 0x02
    PONG = 0x81
    METRIC_RESPONSE = 0x82
    ERROR = 0xFF

class MetricID(IntEnum):
    """Satellite telemetry metrics."""
    OBC_TEMPERATURE = 0x01
    BATTERY_VOLTAGE = 0x02
    UPTIME = 0x03
    RESET_COUNT = 0x04

# Little-endian binary formats for satellite metric values
METRIC_FORMATS = {
    MetricID.OBC_TEMPERATURE: "<f",
    MetricID.BATTERY_VOLTAGE: "<H",
    MetricID.UPTIME: "<I",
    MetricID.RESET_COUNT: "<H",
}

class ErrorCode(IntEnum):
    """Error codes returned by the satellite."""
    UNKNOWN_METRIC = 0x01
    BAD_PACKET = 0x02

class SatelliteProtocolError(ValueError):
    """Indicates an invalid satellite protocol packet."""


def calculate_checksum(packet_type: int, payload: bytes) -> int:
    """Calculate checksum for given packet."""
    return (packet_type + len(payload) + sum(payload)) % 256



def encode_packet(packet_type: int, payload: bytes) -> bytes:
    """Construct a satellite packet with its header and checksum."""
    if len(payload) > MAX_PAYLOAD_SIZE:
        raise ValueError("Payload exceeds max payload size")

    header = bytes([SYNC_BYTE, packet_type, len(payload)])
    checksum = calculate_checksum(packet_type, payload)

    return header + payload + bytes([checksum])

def decode_packet(packet: bytes) -> tuple[int, bytes]:
    """Validate satellite packet and extract its type and payload"""
    if len(packet) < FRAME_OVERHEAD:
        raise SatelliteProtocolError("Packet too short")

    if packet[0] != SYNC_BYTE:
        raise SatelliteProtocolError("Invalid sync byte")

    packet_type = packet[1]
    payload_length = packet[2]

    if len(packet) != FRAME_OVERHEAD + payload_length:
        raise SatelliteProtocolError("Payload length mismatch")

    payload = packet[HEADER_SIZE: -CHECKSUM_SIZE]
    received_checksum = packet[-1]
    expected_checksum = calculate_checksum(packet_type, payload)

    if received_checksum != expected_checksum:
        raise SatelliteProtocolError("Checksum mismatch")

    return packet_type, payload

def build_ping(correlation_id: int) -> bytes:
    """Build a ping command with supplied correlation_id."""
    payload = correlation_id.to_bytes(
        CORRELATION_ID_SIZE, byteorder="little"
    )
    return encode_packet(PacketType.PING, payload)

def build_get_metric(correlation_id: int, metric_id: MetricID) -> bytes:
    """Construct a get metric command for the requested metric"""
    metric = MetricID(metric_id)

    payload = correlation_id.to_bytes(
        CORRELATION_ID_SIZE, byteorder="little"
    ) + bytes([metric])

    return encode_packet(PacketType.GET_METRIC, payload)

def decode_pong(packet: bytes) -> int:
    """validate a pong response and return its correlation ID"""
    packet_type, payload = decode_packet(packet)

    if packet_type != PacketType.PONG:
        raise SatelliteProtocolError("Invalid PONG response")

    if len(payload) != CORRELATION_ID_SIZE:
        raise SatelliteProtocolError("Invalid PONG payload length")

    return int.from_bytes(payload, byteorder="little")

def decode_metric_response(packet: bytes,) -> tuple[int, MetricID, int | float]:
    """Validate and decode a satellite metric response"""
    packet_type, payload = decode_packet(packet)

    if packet_type != PacketType.METRIC_RESPONSE:
        raise SatelliteProtocolError("Invalid METRIC RESPONSE response")

    if len(payload) < CORRELATION_ID_SIZE + 1:
        raise SatelliteProtocolError("Metric response payload too short")

    correlation_id = int.from_bytes(
        payload[:CORRELATION_ID_SIZE], byteorder="little"
    )

    try:
        metric_id = MetricID(payload[CORRELATION_ID_SIZE])
    except ValueError as exc:
        raise SatelliteProtocolError(
            "Unknown metric identifier in response"
        ) from exc

    # validate the value size against the metric data format
    value_format = METRIC_FORMATS[metric_id]
    value_bytes = payload[CORRELATION_ID_SIZE + 1:]

    if len(value_bytes) != struct.calcsize(value_format):
        raise SatelliteProtocolError("Invalid metric value length")

    value = struct.unpack(value_format, value_bytes)[0]

    return correlation_id, metric_id, value

def decode_error_response(packet: bytes) -> tuple[int, ErrorCode]:
    """validate and decode a satellite error response"""
    packet_type, payload = decode_packet(packet)

    if packet_type != PacketType.ERROR:
        raise SatelliteProtocolError("Invalid ERROR response")

    if len(payload) != CORRELATION_ID_SIZE + 1:
        raise SatelliteProtocolError("Invalid ERROR payload length")

    correlation_id = int.from_bytes(
        payload[:CORRELATION_ID_SIZE], byteorder="little"
    )

    try:
        error_code = ErrorCode(payload[CORRELATION_ID_SIZE])
    except ValueError as exc:
        raise SatelliteProtocolError(
            "Unknown satellite error code"
        ) from exc

    return correlation_id, error_code