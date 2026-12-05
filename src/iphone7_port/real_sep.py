"""Native 16.1 SEP staging and boot pipeline for iPhone 7 (D101AP / A10)."""

from __future__ import annotations

import ctypes
import ctypes.util
import shutil
import struct
import tempfile
import time
from pathlib import Path

from .confirm import confirm_action, require_confirmed
from .console import say
from .core import PortError, Project, digest_file, load_json, require, save_json, utc_now
from .device import query_device
from .img4 import im4p_type, split_image, ticket_hash
from .kc import KC

STAGE3_PATCH_OFFSET = 0x2964
STAGE3_ORIG_BYTES = bytes.fromhex("48fe8052284cb672280100b9")
STAGE3_CAVE_OFFSET = 0x1440
STAGE3_CAVE_WORDS = (
    0x52802248,
    0x72BA5808,
    0xB9000128,
    0x52800248,
    0x72BE55C8,
    0xB9000528,
    0x14000546,
)
STAGE3_BRANCH_WORDS = (0x17FFFAB7, 0xD503201F, 0xD503201F)

IBEC_PONGO_STUB = bytes.fromhex(
    "02f73bd542007fb202f71bd502f73bd542004192c2ffffb4"
    "447f00100501c0d20500aef286fc40918720c1a8a72081a8"
    "9f0006eba3ffff549f3f03d53efe1f10000080d2ef030014"
)
IBEC_MMU_LOOP_PATTERN = bytes.fromhex("02f73bd542e47a9202f71bd502f73bd542004192c2ffffb5")
ARM64_NOP = bytes.fromhex("1f2003d5")
PONGO_SLOT_OFFSET = 0x1000
IBEC_SLOT_OFFSET = 0x40000

SEP_REVERT_SITES: tuple[tuple[int, str, str], ...] = (
    (0xFFFFFFF0062D1E7C, "61d0f297", "20440094"),
    (0xFFFFFFF006585210, "4b000014", "77090034"),
    (0xFFFFFFF00658530C, "1f2003d5", "010b0054"),
    (0xFFFFFFF0065819D4, "0f000014", "e1010054"),
    (0xFFFFFFF006581C68, "2f000014", "e1050054"),
    (0xFFFFFFF0062E1A84, "28008052", "48008052"),
    (0xFFFFFFF0062E1AAC, "1f2003d5", "f54f00f9"),
    (0xFFFFFFF0062E1AB0, "1f2003d5", "fc7f1429"),
    (0xFFFFFFF0062E1ABC, "e89700b9", "e8a700b9"),
    (0xFFFFFFF0062E1AD8, "e89740b9", "e8a740b9"),
    (0xFFFFFFF0062E85A4, "08008052", "28008052"),
    (0xFFFFFFF0062E85C0, "f58300b9", "f5731029"),
    (0xFFFFFFF006EBBFCC, "8800000001000000", "9800000002000000"),
    (0xFFFFFFF006EBC3BC, "d000000002000000", "f000000003000000"),
    (0xFFFFFFF006EBD458, "00000000", "01000000"),
)

PONGO_VID = 0x05AC
PONGO_PID = 0x4141


def patch_turdus_pongo_stage3(pongo_bytes: bytes) -> bytes:
    """Redirect PongoOS stage3 DRAM backup target from 0x180000000 to 0x870000000."""
    max_pongo_size = IBEC_SLOT_OFFSET - PONGO_SLOT_OFFSET
    require(len(pongo_bytes) >= STAGE3_PATCH_OFFSET + len(STAGE3_ORIG_BYTES), "Pongo.bin is truncated.")
    require(len(pongo_bytes) <= max_pongo_size, f"Pongo.bin exceeds {max_pongo_size} byte slot.")
    require(
        pongo_bytes[STAGE3_PATCH_OFFSET:STAGE3_PATCH_OFFSET + len(STAGE3_ORIG_BYTES)] == STAGE3_ORIG_BYTES,
        "Unexpected bytes at Pongo.bin stage3 patch site (0x2964).",
    )
    cave_len = len(STAGE3_CAVE_WORDS) * 4
    require(
        pongo_bytes[STAGE3_CAVE_OFFSET:STAGE3_CAVE_OFFSET + cave_len] == b"\x00" * cave_len,
        "Expected empty code cave at Pongo.bin offset 0x1440.",
    )
    buf = bytearray(pongo_bytes)
    buf[STAGE3_PATCH_OFFSET:STAGE3_PATCH_OFFSET + 12] = struct.pack("<3I", *STAGE3_BRANCH_WORDS)
    buf[STAGE3_CAVE_OFFSET:STAGE3_CAVE_OFFSET + cave_len] = struct.pack(
        f"<{len(STAGE3_CAVE_WORDS)}I", *STAGE3_CAVE_WORDS
    )
    return bytes(buf)


def build_ibec_pongo_raw(ibec_raw: bytes, patched_pongo: bytes) -> bytes:
    """Assemble stub + patched PongoOS + NOP-patched iBEC raw payload."""
    max_pongo_size = IBEC_SLOT_OFFSET - PONGO_SLOT_OFFSET
    require(len(patched_pongo) <= max_pongo_size, f"Patched Pongo.bin exceeds {max_pongo_size} bytes.")
    count = ibec_raw.count(IBEC_MMU_LOOP_PATTERN)
    require(count == 1, f"Expected 1 iBEC MMU/cache loop pattern, found {count}.")
    patched_ibec = ibec_raw.replace(IBEC_MMU_LOOP_PATTERN, ARM64_NOP * 6, 1)
    stub_padded = IBEC_PONGO_STUB.ljust(PONGO_SLOT_OFFSET, b"\x00")
    pongo_padded = patched_pongo.ljust(max_pongo_size, b"\x00")
    return stub_padded + pongo_padded + patched_ibec


def build_ibec_pongo(
    project: Project,
    ibec_img4: Path,
    patched_pongo: bytes,
    ticket_path: Path,
    out_img4: Path,
) -> Path:
    """Extract raw iBEC, prepend patched PongoOS wrapper, and wrap as signed ibec IMG4."""
    img4_tool = project.tool("img4")
    with tempfile.TemporaryDirectory(prefix="ibec-pongo-") as tmp:
        tmp_dir = Path(tmp)
        ibec_raw_path = tmp_dir / "iBEC.raw"
        combined_raw_path = tmp_dir / "iBEC-pongo.raw"
        project.run([img4_tool, "-i", str(ibec_img4), "-o", str(ibec_raw_path)])
        combined = build_ibec_pongo_raw(ibec_raw_path.read_bytes(), patched_pongo)
        combined_raw_path.write_bytes(combined)
        out_img4.parent.mkdir(parents=True, exist_ok=True)
        project.run([
            img4_tool, "-i", str(combined_raw_path), "-o", str(out_img4),
            "-A", "-T", "ibec", "-M", str(ticket_path),
        ])
    payload, ticket = split_image(out_img4.read_bytes())
    require(im4p_type(payload) == "ibec", "Wrapped iBEC-pongo IMG4 does not have type 'ibec'.")
    require(ticket == ticket_path.read_bytes(), "Wrapped iBEC-pongo IM4M mismatch.")
    return out_img4


def revert_sep_patches(wake_raw: bytearray, pristine_raw: bytes, offset_fn) -> int:
    """Restore the 15 SEP-downgrade patch sites back to pristine 16.1 bytes."""
    for va, patched_hex, orig_hex in SEP_REVERT_SITES:
        patched = bytes.fromhex(patched_hex)
        orig = bytes.fromhex(orig_hex)
        require(len(patched) == len(orig), f"Length mismatch at {hex(va)}.")
        off = offset_fn(va)
        current = bytes(wake_raw[off:off + len(orig)])
        expected_orig = pristine_raw[off:off + len(orig)]
        require(
            current == patched,
            f"Unexpected wakefix bytes at {hex(va)} (off {hex(off)}): got {current.hex()}, expected {patched_hex}.",
        )
        require(
            expected_orig == orig,
            f"Unexpected pristine bytes at {hex(va)} (off {hex(off)}): got {expected_orig.hex()}, expected {orig_hex}.",
        )
        wake_raw[off:off + len(orig)] = orig
    return len(SEP_REVERT_SITES)


def build_real_sep_kernel(
    project: Project,
    wake_kc_path: Path,
    pristine_kc_path: Path,
    ticket_path: Path,
    out_img4: Path,
) -> Path:
    """Create a 16.1 Real-SEP kernelcache.img4 by reverting the 15 SEP-downgrade patches."""
    require(wake_kc_path.is_file(), f"Missing wakefix kernelcache: {wake_kc_path}")
    require(pristine_kc_path.is_file(), f"Missing pristine 16.1 kernel: {pristine_kc_path}")
    require(ticket_path.is_file(), f"Missing IM4M ticket: {ticket_path}")

    wake_kc = KC(wake_kc_path)
    pristine_raw = pristine_kc_path.read_bytes()
    require(len(wake_kc.data) == len(pristine_raw), "Wakefix and pristine kernel sizes do not match.")

    patched = bytearray(wake_kc.data)
    reverted = revert_sep_patches(patched, pristine_raw, wake_kc.offset)
    require(reverted == len(SEP_REVERT_SITES), "Incomplete SEP patch reversion.")

    out_img4.parent.mkdir(parents=True, exist_ok=True)
    raw_out = out_img4.parent / "kernelcache.raw"
    raw_out.write_bytes(patched)

    img4_tool = project.tool("img4")
    project.run([
        img4_tool, "-i", str(raw_out), "-o", str(out_img4),
        "-A", "-T", "rkrn", "-M", str(ticket_path),
    ])
    payload, ticket = split_image(out_img4.read_bytes())
    require(im4p_type(payload) == "rkrn", "Wrapped Real-SEP kernel IMG4 does not have type 'rkrn'.")
    require(ticket == ticket_path.read_bytes(), "Wrapped Real-SEP kernel IM4M mismatch.")
    return out_img4


def prepare_real_sep(
    project: Project,
    *,
    pongo_bin: Path | None = None,
    sep_module: Path | None = None,
    sep16_im4p: Path | None = None,
) -> dict:
    """Stage Real-SEP boot artifacts into work/real-sep-16 without touching output/ios16."""
    out_dir = project.work / "real-sep-16"
    out_dir.mkdir(parents=True, exist_ok=True)

    ios16_dir = project.output / "ios16"
    ibec_img4 = ios16_dir / "iBEC.img4"
    stock_sep_img4 = ios16_dir / "sep.img4"
    ticket_path = ios16_dir / "build.im4m"
    wake_kc = project.work / "hc3-bb-ice16-wakefix/kernelcache.raw"
    pristine_kc = project.work / "kernel-inputs/ipad_target/kernel.research.raw"

    for required in (ibec_img4, stock_sep_img4, ticket_path, wake_kc, pristine_kc):
        require(required.is_file(), f"Missing required SevenUP artifact: {required}")

    sep_pl, sep_tk = split_image(stock_sep_img4.read_bytes())
    require(im4p_type(sep_pl) == "sepi", f"Expected stock sep.img4 type 'sepi', got {im4p_type(sep_pl)!r}.")
    require(sep_tk == ticket_path.read_bytes(), "Stock sep.img4 IM4M does not match build.im4m.")

    pongo_src = pongo_bin or (out_dir / "Pongo.turdus.bin")
    module_src = sep_module or (out_dir / "sep_racer.bin")
    sep16_src = sep16_im4p or (out_dir / "sep-firmware.j71b.RELEASE.im4p")
    for src in (pongo_src, module_src, sep16_src):
        require(src.is_file(), f"Missing Real-SEP input file: {src}")

    staged_pongo_orig = out_dir / "Pongo.turdus.bin"
    staged_module = out_dir / "sep_racer.bin"
    staged_sep16 = out_dir / "sep-firmware.j71b.RELEASE.im4p"
    if pongo_src.resolve() != staged_pongo_orig.resolve():
        shutil.copy2(pongo_src, staged_pongo_orig)
    if module_src.resolve() != staged_module.resolve():
        shutil.copy2(module_src, staged_module)
    if sep16_src.resolve() != staged_sep16.resolve():
        shutil.copy2(sep16_src, staged_sep16)

    patched_pongo = patch_turdus_pongo_stage3(staged_pongo_orig.read_bytes())
    staged_pongo_patched = out_dir / "Pongo.patched.bin"
    staged_pongo_patched.write_bytes(patched_pongo)

    ibec_pongo_img4 = out_dir / "iBEC-pongo-turdus.img4"
    build_ibec_pongo(project, ibec_img4, patched_pongo, ticket_path, ibec_pongo_img4)

    kernel_img4 = out_dir / "kernelcache.img4"
    build_real_sep_kernel(project, wake_kc, pristine_kc, ticket_path, kernel_img4)

    receipt = {
        "schema": 1,
        "at": utc_now(),
        "ticket_sha384": ticket_hash(ticket_path.read_bytes()),
        "reverted_sites": len(SEP_REVERT_SITES),
        "artifacts": {
            "pongo_orig": {"path": str(staged_pongo_orig), **digest_file(staged_pongo_orig)},
            "pongo_patched": {"path": str(staged_pongo_patched), **digest_file(staged_pongo_patched)},
            "sep_module": {"path": str(staged_module), **digest_file(staged_module)},
            "sep16_im4p": {"path": str(staged_sep16), **digest_file(staged_sep16)},
            "ibec_pongo": {"path": str(ibec_pongo_img4), **digest_file(ibec_pongo_img4)},
            "kernelcache_raw": {"path": str(out_dir / "kernelcache.raw"), **digest_file(out_dir / "kernelcache.raw")},
            "kernelcache_img4": {"path": str(kernel_img4), **digest_file(kernel_img4)},
            "stock_sep_img4": {"path": str(stock_sep_img4), **digest_file(stock_sep_img4)},
        },
    }
    save_json(out_dir / "receipt.json", receipt)
    say(f"Prepared Real-SEP 16.1 artifacts in {out_dir}", "success")
    return receipt


def load_libusb():
    """Load libusb-1.0 shared library via ctypes."""
    candidates = [
        "/opt/homebrew/lib/libusb-1.0.dylib",
        "/usr/local/lib/libusb-1.0.dylib",
        ctypes.util.find_library("usb-1.0"),
    ]
    for candidate in candidates:
        if not candidate:
            continue
        try:
            lib = ctypes.CDLL(candidate)
            break
        except OSError:
            continue
    else:
        raise PortError("Missing libusb-1.0.dylib. Install libusb via Homebrew.")

    c_vp = ctypes.c_void_p
    c_u8_p = ctypes.POINTER(ctypes.c_uint8)
    c_int_p = ctypes.POINTER(ctypes.c_int)

    lib.libusb_init.argtypes = [ctypes.POINTER(c_vp)]
    lib.libusb_init.restype = ctypes.c_int
    lib.libusb_exit.argtypes = [c_vp]
    lib.libusb_exit.restype = None
    lib.libusb_open_device_with_vid_pid.argtypes = [c_vp, ctypes.c_uint16, ctypes.c_uint16]
    lib.libusb_open_device_with_vid_pid.restype = c_vp
    lib.libusb_close.argtypes = [c_vp]
    lib.libusb_close.restype = None
    lib.libusb_claim_interface.argtypes = [c_vp, ctypes.c_int]
    lib.libusb_claim_interface.restype = ctypes.c_int
    lib.libusb_release_interface.argtypes = [c_vp, ctypes.c_int]
    lib.libusb_release_interface.restype = ctypes.c_int
    lib.libusb_control_transfer.argtypes = [
        c_vp, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint16, ctypes.c_uint16,
        c_u8_p, ctypes.c_uint16, ctypes.c_uint,
    ]
    lib.libusb_control_transfer.restype = ctypes.c_int
    lib.libusb_bulk_transfer.argtypes = [
        c_vp, ctypes.c_uint8, c_u8_p, ctypes.c_int, c_int_p, ctypes.c_uint,
    ]
    lib.libusb_bulk_transfer.restype = ctypes.c_int
    return lib


def open_pongo(lib, *, timeout: float = 30.0):
    """Wait for PongoOS USB device (05ac:4141) and claim interface 0."""
    ctx = ctypes.c_void_p()
    rc = lib.libusb_init(ctypes.byref(ctx))
    require(rc == 0, f"libusb_init failed ({rc}).")
    deadline = time.monotonic() + timeout
    handle = None
    try:
        while time.monotonic() < deadline:
            handle = lib.libusb_open_device_with_vid_pid(ctx, PONGO_VID, PONGO_PID)
            if handle:
                break
            time.sleep(0.25)
        require(bool(handle), "Timed out waiting for PongoOS USB device (05ac:4141).")
        rc = lib.libusb_claim_interface(handle, 0)
        require(rc == 0, f"libusb_claim_interface(0) failed ({rc}).")
        return ctx, handle
    except Exception:
        if handle:
            lib.libusb_close(handle)
        lib.libusb_exit(ctx)
        raise


def close_pongo(lib, ctx, handle) -> None:
    try:
        if handle:
            lib.libusb_release_interface(handle, 0)
            lib.libusb_close(handle)
    finally:
        if ctx:
            lib.libusb_exit(ctx)


def _ctrl_out(lib, handle, request: int, value: int, data: bytes = b"", timeout_ms: int = 5000) -> None:
    buf = (ctypes.c_uint8 * len(data))(*data) if data else None
    rc = lib.libusb_control_transfer(handle, 0x21, request, value, 0, buf, len(data), timeout_ms)
    require(rc >= 0, f"PongoOS control OUT (req={request}, val={value}) failed ({rc}).")


def _ctrl_in(lib, handle, request: int, length: int, timeout_ms: int = 5000) -> bytes:
    buf = (ctypes.c_uint8 * length)()
    rc = lib.libusb_control_transfer(handle, 0xA1, request, 0, 0, buf, length, timeout_ms)
    require(rc >= 0, f"PongoOS control IN (req={request}) failed ({rc}).")
    return bytes(buf[:rc])


def pongo_drain(lib, handle) -> str:
    """Read pending stdout bytes from PongoOS."""
    chunks = []
    for _ in range(32):
        data = _ctrl_in(lib, handle, 1, 512)
        if not data:
            break
        chunks.append(data)
    return b"".join(chunks).decode("utf-8", errors="replace")


def pongo_upload(lib, handle, data: bytes, *, chunk_size: int = 0x100000) -> None:
    """Upload a payload into PongoOS loader buffer via EP 0x02 bulk transfer."""
    _ctrl_out(lib, handle, 1, 0, struct.pack("<I", len(data)))
    offset = 0
    while offset < len(data):
        part = data[offset:offset + chunk_size]
        buf = (ctypes.c_uint8 * len(part))(*part)
        transferred = ctypes.c_int(0)
        rc = lib.libusb_bulk_transfer(handle, 0x02, buf, len(part), ctypes.byref(transferred), 10000)
        require(rc == 0, f"PongoOS bulk upload failed at {offset}/{len(data)} ({rc}).")
        require(transferred.value > 0, "PongoOS bulk upload stalled (0 bytes transferred).")
        offset += transferred.value
    if len(data) % 512 == 0:
        empty = (ctypes.c_uint8 * 1)()
        transferred = ctypes.c_int(0)
        lib.libusb_bulk_transfer(handle, 0x02, empty, 0, ctypes.byref(transferred), 2000)


def pongo_cmd(lib, handle, command: str, *, wait_after: bool = True, timeout: float = 20.0) -> str:
    """Send a shell command to PongoOS and optionally wait for completion."""
    payload = (command.rstrip("\r\n") + "\n").encode("utf-8")
    require(len(payload) <= 512, "PongoOS command exceeds 512 bytes.")
    _ctrl_out(lib, handle, 4, 0xFFFF)
    if not wait_after:
        buf = (ctypes.c_uint8 * len(payload))(*payload)
        lib.libusb_control_transfer(handle, 0x21, 3, 0, 0, buf, len(payload), 5000)
        return ""
    _ctrl_out(lib, handle, 3, 0, payload)
    deadline = time.monotonic() + timeout
    out = []
    while time.monotonic() < deadline:
        out.append(pongo_drain(lib, handle))
        status = _ctrl_in(lib, handle, 2, 1)
        if status and status[0] == 0:
            out.append(pongo_drain(lib, handle))
            return "".join(out)
        time.sleep(0.1)
    raise PortError(f"PongoOS command timed out: {command}")


def boot_real_sep(project: Project) -> None:
    """Boot the iPhone 7 from DFU with Real 16.1 SEP (turdusra1n -X Preboot path or iBEC-pongo)."""
    require_confirmed(project)
    out_dir = project.work / "real-sep-16"
    receipt_path = out_dir / "receipt.json"
    require(receipt_path.is_file(), "Real-SEP artifacts not prepared. Run 'prepare-real-sep' first.")
    load_json(receipt_path)

    ios16_dir = project.output / "ios16"
    stock_sep = ios16_dir / "sep.img4"
    sep16_im4p = out_dir / "sep-firmware.j71b.RELEASE.im4p"
    turdus_bin = out_dir / "turdusra1n"
    iboot_preboot = out_dir / "iBoot-preboot-ibss.img4"

    if turdus_bin.is_file() and iboot_preboot.is_file():
        for path in (stock_sep, sep16_im4p):
            require(path.is_file(), f"Missing boot artifact: {path}")
        confirm_action(
            "This will boot the connected DFU iPhone 7 with Real 16.1 SEP via turdusra1n -X into /dev/disk1s8.",
            "BOOT REAL SEP",
        )
        query_device(project, require_dfu=True)
        project.run([
            str(turdus_bin), "-t", str(iboot_preboot),
            "-i", str(stock_sep), "-p", str(sep16_im4p), "-X",
        ], timeout=240, live=True)
        boot_args = project.profile.get("system_boot_args", "rd=disk1s8 cs_enforcement_disable=1 -v keepsyms=1")
        say("Connecting to PongoOS USB (05ac:4141) after sep pwn...", "info")
        lib = load_libusb()
        ctx, handle = open_pongo(lib, timeout=20.0)
        try:
            pongo_drain(lib, handle)
            say(pongo_cmd(lib, handle, f"xargs {boot_args}").strip() or "xargs ok", "info")
            pongo_cmd(lib, handle, "xfb")
            pongo_cmd(lib, handle, "bootux", wait_after=False)
        finally:
            close_pongo(lib, ctx, handle)
        say("Real-SEP 16.1 boot handed off to XNU.", "success")
        return

    ibss = ios16_dir / "iBSS.img4"
    devicetree = ios16_dir / "devicetree.img4"
    trustcache = ios16_dir / "trustcache.img4"
    ibec_pongo = out_dir / "iBEC-pongo-turdus.img4"
    kernel = out_dir / "kernelcache.img4"
    sep_module = out_dir / "sep_racer.bin"

    for path in (ibss, devicetree, trustcache, stock_sep, ibec_pongo, kernel, sep_module, sep16_im4p):
        require(path.is_file(), f"Missing boot artifact: {path}")

    confirm_action(
        "This will boot the connected DFU iPhone 7 with Real 16.1 SEP (sep_racer) into /dev/disk1s8.",
        "BOOT REAL SEP",
    )

    identity = query_device(project, require_dfu=True)
    ecid = identity["ECID"]
    gaster = project.tool("gaster")
    irecovery = project.tool("irecovery")

    project.run([gaster, "pwn"])
    project.run([gaster, "reset"])
    time.sleep(1.0)

    project.run([irecovery, "-i", ecid, "-f", str(ibss)], private=True)
    time.sleep(2.0)
    project.run([irecovery, "-i", ecid, "-f", str(ibec_pongo)], private=True)
    project.run([irecovery, "-i", ecid, "-c", "go"], private=True)
    time.sleep(2.0)
    project.run([irecovery, "-i", ecid, "-f", str(devicetree)], private=True)
    project.run([irecovery, "-i", ecid, "-c", "devicetree"], private=True)
    project.run([irecovery, "-i", ecid, "-f", str(trustcache)], private=True)
    project.run([irecovery, "-i", ecid, "-c", "firmware"], private=True)
    project.run([irecovery, "-i", ecid, "-f", str(kernel)], private=True)
    time.sleep(1.0)
    project.run([irecovery, "-i", ecid, "-c", "bootx"], private=True)

    say("Waiting for PongoOS USB (05ac:4141)...", "info")
    lib = load_libusb()
    ctx, handle = open_pongo(lib, timeout=30.0)
    try:
        pongo_drain(lib, handle)
        pongo_upload(lib, handle, sep_module.read_bytes())
        say(pongo_cmd(lib, handle, "modload").strip() or "modload ok", "info")
        pongo_upload(lib, handle, stock_sep.read_bytes())
        say(pongo_cmd(lib, handle, "sep sepfw").strip() or "sep sepfw ok", "info")
        pongo_upload(lib, handle, sep16_im4p.read_bytes())
        say(pongo_cmd(lib, handle, "sep payload").strip() or "sep payload ok", "info")
        say(pongo_cmd(lib, handle, "sep sep_flag 0x12").strip() or "sep_flag ok", "info")
        say(pongo_cmd(lib, handle, "sep pwn").strip() or "sep pwn ok", "info")
        pongo_cmd(lib, handle, "xfb")
        pongo_cmd(lib, handle, "bootux", wait_after=False)
    finally:
        close_pongo(lib, ctx, handle)

    say("Real-SEP boot sequence handed off to XNU.", "success")
