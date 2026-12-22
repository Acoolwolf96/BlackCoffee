"""Ground station frame encoding, decoding and validation"""

import struct
import zlib
import time
from dataclasses import dataclass

# Frame identification
MAGIC = b"GS"
VERSION = 0x01

# Binary frame formats
HEADER_FORMAT = ">2sBIQH"
CRC_FORMAT = ">I"

# Frame sizes and payload limits.
HEADER_SIZE = struct.calcsize(HEADER_FORMAT)
CRC_SIZE = struct.calcsize(CRC_FORMAT)
FRAME_OVERHEAD = HEADER_SIZE + CRC_SIZE
MAX_PAYLOAD_SIZE = 256
MAX_FRAME_SIZE = MAX_PAYLOAD_SIZE + FRAME_OVERHEAD


class GroundStationProtocolError(ValueError):
    """Indicates an invalid ground station frame."""

@dataclass(frozen=True)
class GroundStationFrame:
    """Represents a decoded and validated ground station frame"""
    sequence: int
    timestamp: int
    payload: bytes


def calculate_crc(data: bytes) -> int:
    """Calculate the CRC32 of the supplied frame data."""
    return zlib.crc32(data)

def encode_frame(
    sequence: int, timestamp: int, payload: bytes
) -> bytes:
    """Construct a ground station frame with its header and CRC."""
    if len(payload) > MAX_PAYLOAD_SIZE:
        raise ValueError("Ground station payload exceeds max payload size")

    header = struct.pack(
        HEADER_FORMAT,
        MAGIC,
        VERSION,
        sequence,
        timestamp,
        len(payload),
    )

    frame_data = header + payload
    crc = calculate_crc(frame_data)

    return frame_data + struct.pack(CRC_FORMAT, crc)

def decode_frame(frame: bytes) -> GroundStationFrame:
    """validate and decode a ground station frame."""
    if len(frame) < FRAME_OVERHEAD:
        raise GroundStationProtocolError("Frame too short")

    magic, version, sequence, timestamp, payload_length = struct.unpack(
        HEADER_FORMAT, frame[:HEADER_SIZE]
    )
    if magic != MAGIC:
        raise GroundStationProtocolError("Invalid magic bytes")

    if version != VERSION:
        raise GroundStationProtocolError("Invalid protocol version")

    if payload_length > MAX_PAYLOAD_SIZE:
        raise GroundStationProtocolError("Payload exceeds max payload size")

    if len(frame) != FRAME_OVERHEAD + payload_length:
        raise GroundStationProtocolError("Payload length mismatch")

    payload = frame[HEADER_SIZE:-CRC_SIZE]

    #validate frame integrity
    received_crc = struct.unpack(CRC_FORMAT, frame[-CRC_SIZE:])[0]
    expected_crc = calculate_crc(frame[:-CRC_SIZE])

    if received_crc != expected_crc:
        raise GroundStationProtocolError("CRC32 mismatch")

    return GroundStationFrame(sequence, timestamp, payload)

def build_command_frame(sequence: int, payload: bytes) -> bytes:
    """Construct a command frame with the current timestamp"""
    if not payload:
        raise ValueError("Command payload cannot be empty")

    timestamp = time.time_ns() // 1_000_000

    return encode_frame(sequence, timestamp, payload)

def decode_ack(frame: bytes) -> GroundStationFrame:
    """Validate and decode acknowledgement frame."""

    ack = decode_frame(frame)

    if ack.payload:
        raise GroundStationProtocolError("ACK payload must be empty")
    return ack

def decode_response_frame(frame: bytes) -> GroundStationFrame:
    """Validate and decode a ground station response frame."""

    response = decode_frame(frame)

    if not response.payload:
        raise GroundStationProtocolError("Response payload cannot be empty")
    return response