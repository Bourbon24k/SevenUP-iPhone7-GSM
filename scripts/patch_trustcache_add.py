#!/usr/bin/env python3
"""Append 20-byte SHA-256 CDHashes to output/ios16/trustcache.img4 and update receipt.json.

Used when installing native iPhone 8 iOS 16.1 (20B82) system apps such as
MobilePhone.app and Calculator.app into /Applications/ on the iPadOS-based
SevenUP rootfs.

Usage:
    python3 scripts/patch_trustcache_add.py <cdhash_hex> [<cdhash_hex> ...]
"""

import hashlib
import json
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IMG4 = ROOT / "Darwin" / "img4"
OUT_DIR = ROOT / "output" / "ios16"
TC_PATH = OUT_DIR / "trustcache.img4"
IM4M_PATH = OUT_DIR / "build.im4m"
RECEIPT_PATH = OUT_DIR / "receipt.json"


def main() -> int:
    if len(sys.argv) < 2:
        print(f"Usage: {sys.argv[0]} <40-hex-char-cdhash> [...]", file=sys.stderr)
        return 2

    new_hashes: list[bytes] = []
    for raw in sys.argv[1:]:
        h = bytes.fromhex(raw.strip())
        if len(h) != 20:
            raise SystemExit(f"CDHash must be 20 bytes (40 hex chars), got {len(h)}: {raw}")
        new_hashes.append(h)

    for required in (IMG4, TC_PATH, IM4M_PATH, RECEIPT_PATH):
        if not required.is_file():
            raise SystemExit(f"Missing required file: {required}")

    backup = TC_PATH.with_suffix(".img4.bak")
    if not backup.exists():
        shutil.copy2(TC_PATH, backup)
        print(f"[+] Created one-time backup: {backup}")

    with tempfile.TemporaryDirectory(prefix="tc-patch-") as td:
        td_path = Path(td)
        cur_bin = td_path / "tc_cur.bin"
        new_bin = td_path / "tc_new.bin"
        ver_bin = td_path / "tc_verify.bin"

        subprocess.check_call([str(IMG4), "-i", str(TC_PATH), "-o", str(cur_bin)])
        data = cur_bin.read_bytes()
        ver, uuid, count = struct.unpack("<I16sI", data[:24])
        if ver != 1 or len(data) != 24 + count * 22:
            raise SystemExit(f"Unexpected trustcache v{ver} length {len(data)} (count={count})")

        entries: dict[bytes, bytes] = {}
        for i in range(count):
            off = 24 + i * 22
            entries[data[off : off + 20]] = data[off + 20 : off + 22]

        for h in new_hashes:
            entries[h] = b"\x00\x00"

        out = bytearray(struct.pack("<I16sI", ver, uuid, len(entries)))
        for h in sorted(entries):
            out += h + entries[h]
        new_bin.write_bytes(out)

        subprocess.check_call([
            str(IMG4), "-i", str(new_bin),
            "-o", str(TC_PATH),
            "-M", str(IM4M_PATH),
            "-A", "-T", "rtsc",
        ])
        subprocess.check_call([str(IMG4), "-i", str(TC_PATH), "-o", str(ver_bin)])
        if ver_bin.read_bytes() != bytes(out):
            raise SystemExit("Trustcache round-trip verification failed!")

    img_bytes = TC_PATH.read_bytes()
    receipt = json.loads(RECEIPT_PATH.read_text())
    receipt["images"]["trustcache.img4"] = {
        "md5": hashlib.md5(img_bytes).hexdigest(),
        "sha1": hashlib.sha1(img_bytes).hexdigest(),
        "sha256": hashlib.sha256(img_bytes).hexdigest(),
    }
    RECEIPT_PATH.write_text(json.dumps(receipt, indent=2) + "\n")
    print(f"[+] Trustcache entries: {count} -> {len(entries)}")
    print(f"[+] Updated {TC_PATH} (sha256={receipt['images']['trustcache.img4']['sha256']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
