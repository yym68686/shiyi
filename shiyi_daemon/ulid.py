from __future__ import annotations

import secrets
from datetime import datetime


_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def ulid(dt: datetime) -> str:
    ts_ms = int(dt.timestamp() * 1000)
    if ts_ms < 0 or ts_ms >= 2**48:
        raise ValueError("timestamp out of range for ULID")

    time_bytes = ts_ms.to_bytes(6, "big", signed=False)
    rand_bytes = secrets.token_bytes(10)
    data = time_bytes + rand_bytes  # 16 bytes / 128 bits

    value = int.from_bytes(data, "big", signed=False)
    value <<= 2  # pad to 130 bits

    chars = []
    for i in range(26):
        shift = (25 - i) * 5
        idx = (value >> shift) & 0x1F
        chars.append(_ALPHABET[idx])
    return "".join(chars)

