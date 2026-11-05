"""Generate a device key and the SQL that stores its SHA-256 hash (PRD §13.3).

Usage:
    python scripts/gen_device_key.py esp32
    python scripts/gen_device_key.py vision

The key is printed once. Put it in the password manager and in the device's
config (ESP32: include/secrets.h, PC: vision/.env). Never commit it.
Running the UPDATE replaces (rotates) the device's previous key.
"""

from __future__ import annotations

import hashlib
import secrets
import sys

ROOM_ID = "00000000-0000-0000-0000-000000000001"
KINDS = ("esp32", "vision")


def make_key() -> str:
    # 32 bytes -> 43 url-safe characters.
    return secrets.token_urlsafe(32)


def key_hash(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[1] not in KINDS:
        print(f"usage: python {argv[0]} {{{'|'.join(KINDS)}}}", file=sys.stderr)
        return 2
    kind = argv[1]
    key = make_key()
    print(f"Device key for {kind} (store it now, it is not saved anywhere):\n")
    print(f"    {key}\n")
    print("Run in the Supabase SQL editor:\n")
    print(
        f"update public.devices set key_hash = '{key_hash(key)}'\n"
        f" where room_id = '{ROOM_ID}' and kind = '{kind}';"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
