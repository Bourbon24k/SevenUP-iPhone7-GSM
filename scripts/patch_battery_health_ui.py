#!/usr/bin/env python3
"""Patch iOS 16.1 (20B82) BatteryUsageUI to display real Battery Health percentage.

Fixes two issues on SevenUP iPhone 7 (D101AP) running iOS 16.1:
1. Infinite spinner / "Unable to determine battery health" caused by missing
   genuine-battery / management-state support on A10 + iOS 16.1.
2. Em-dash ("—") displayed instead of the numeric capacity percentage when
   Battery Service State == 5.

The script verifies every original instruction before patching and updates the
SHA-256 CodeDirectory page hashes in LC_CODE_SIGNATURE so the patched binary
passes code-signature validation.

Usage:
    python3 scripts/patch_battery_health_ui.py BatteryUsageUI.orig BatteryUsageUI.patched
"""

import hashlib
import struct
import sys
from pathlib import Path

PATCHES = [
    # (file_offset, expected_bytes, replacement_bytes, description)
    (0x29DBC, bytes.fromhex("c0000034"), bytes.fromhex("1f2003d5"), "skip getManagementState == 0 check (cbz -> nop)"),
    (0x29E0C, bytes.fromhex("e0179f1a"), bytes.fromhex("00008052"), "skip genuineBatteryStatus == -1 check (cset -> mov w0, #0)"),
    (0x12790, bytes.fromhex("010d0054"), bytes.fromhex("68000014"), "bypass serviceState == 5 dash branch (b.ne -> b)"),
]


def find_code_signature(buf: bytes) -> tuple[int, int]:
    magic, _, _, _, ncmds, _, _, _ = struct.unpack_from("<IIIIIIII", buf, 0)
    if magic != 0xFEEDFACF:
        raise ValueError(f"Expected 64-bit Mach-O (0xfeedfacf), got {magic:#x}")
    off = 32
    for _ in range(ncmds):
        cmd, cmdsize = struct.unpack_from("<II", buf, off)
        if cmd == 0x1D:  # LC_CODE_SIGNATURE
            dataoff, datasize = struct.unpack_from("<II", buf, off + 8)
            return dataoff, datasize
        off += cmdsize
    raise ValueError("LC_CODE_SIGNATURE not found")


def update_codedirectory_hashes(buf: bytearray, touched_offsets: list[int]) -> list[int]:
    cs_off, _ = find_code_signature(buf)
    sb_magic, _, count = struct.unpack_from(">III", buf, cs_off)
    if sb_magic != 0xFADE0CC0:
        raise ValueError(f"Expected SuperBlob (0xfade0cc0), got {sb_magic:#x}")

    updated_pages: list[int] = []
    for i in range(count):
        _, blob_off = struct.unpack_from(">II", buf, cs_off + 12 + i * 8)
        cd_off = cs_off + blob_off
        cd_magic, _, _, _, hash_off, _, _, n_code_slots, code_limit, hash_size, hash_type, _, page_shift = (
            struct.unpack_from(">IIIIIIIIIbbbb", buf, cd_off)
        )
        if cd_magic != 0xFADE0C02:
            continue
        if hash_type != 2 or hash_size != 32:  # SHA-256
            continue
        page_size = 1 << page_shift
        pages = sorted({off // page_size for off in touched_offsets})
        for page in pages:
            if page >= n_code_slots:
                raise ValueError(f"Page {page} out of range (nCodeSlots={n_code_slots})")
            start = page * page_size
            end = min(start + page_size, code_limit)
            digest = hashlib.sha256(buf[start:end]).digest()
            slot_off = cd_off + hash_off + page * hash_size
            buf[slot_off : slot_off + hash_size] = digest
            updated_pages.append(page)
    if not updated_pages:
        raise ValueError("No SHA-256 CodeDirectory found to update")
    return updated_pages


def main() -> int:
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <input_BatteryUsageUI> <output_BatteryUsageUI>", file=sys.stderr)
        return 2

    src = Path(sys.argv[1])
    dst = Path(sys.argv[2])
    buf = bytearray(src.read_bytes())

    for off, expected, replacement, desc in PATCHES:
        actual = bytes(buf[off : off + len(expected)])
        if actual != expected:
            raise SystemExit(
                f"Mismatch at {off:#x} ({desc}): expected {expected.hex()}, found {actual.hex()}. "
                "Is this iOS 16.1 (20B82) BatteryUsageUI?"
            )
        buf[off : off + len(replacement)] = replacement
        print(f"[+] Patched {off:#x}: {expected.hex()} -> {replacement.hex()} ({desc})")

    pages = update_codedirectory_hashes(buf, [p[0] for p in PATCHES])
    print(f"[+] Updated SHA-256 CodeDirectory hashes for pages: {pages}")

    dst.write_bytes(buf)
    print(f"[+] Wrote patched binary to {dst}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
