import os
import time
from uuid import UUID


def uuid7() -> UUID:
    """RFC 9562 UUIDv7: 48-bit Unix ms timestamp, then random bits; sorts by creation time."""
    value = (time.time_ns() // 1_000_000) << 80 | int.from_bytes(os.urandom(10)) & ((1 << 80) - 1)
    value = value & ~(0xF << 76) | (0x7 << 76)
    value = value & ~(0x3 << 62) | (0x2 << 62)
    return UUID(int=value)
