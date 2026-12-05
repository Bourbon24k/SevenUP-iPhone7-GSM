"""Tests for Real 16.1 SEP staging, PongoOS stage3 patching, and boot orchestration."""

import io
import struct
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from iphone7_port.cli import main
from iphone7_port.core import PortError, Project
from iphone7_port.img4 import im4p_type, pack, split_image, wrap
from iphone7_port.real_sep import (
    ARM64_NOP,
    IBEC_MMU_LOOP_PATTERN,
    IBEC_PONGO_STUB,
    IBEC_SLOT_OFFSET,
    PONGO_SLOT_OFFSET,
    SEP_REVERT_SITES,
    STAGE3_CAVE_OFFSET,
    STAGE3_CAVE_WORDS,
    STAGE3_ORIG_BYTES,
    STAGE3_PATCH_OFFSET,
    boot_real_sep,
    build_ibec_pongo_raw,
    patch_turdus_pongo_stage3,
    prepare_real_sep,
    revert_sep_patches,
)

ROOT = Path(__file__).resolve().parents[1]


class RealSepTests(unittest.TestCase):
    def make_project(self, temp: str) -> Project:
        root = Path(temp)
        (root / "profiles").mkdir()
        for name in ("d10-20b82.json", "sources.lock.json"):
            (root / "profiles" / name).write_bytes((ROOT / "profiles" / name).read_bytes())
        p = Project(root)
        p.initialize()
        return p

    def test_patch_turdus_pongo_stage3_and_rejects_mismatch(self):
        pongo = bytearray(238128)
        pongo[STAGE3_PATCH_OFFSET:STAGE3_PATCH_OFFSET + len(STAGE3_ORIG_BYTES)] = STAGE3_ORIG_BYTES
        patched = patch_turdus_pongo_stage3(bytes(pongo))
        self.assertEqual(len(patched), len(pongo))
        self.assertEqual(
            struct.unpack_from("<3I", patched, STAGE3_PATCH_OFFSET),
            (0x17FFFAB7, 0xD503201F, 0xD503201F),
        )
        self.assertEqual(
            struct.unpack_from(f"<{len(STAGE3_CAVE_WORDS)}I", patched, STAGE3_CAVE_OFFSET),
            STAGE3_CAVE_WORDS,
        )
        pongo[STAGE3_PATCH_OFFSET] ^= 0xFF
        with self.assertRaisesRegex(PortError, "stage3 patch site"):
            patch_turdus_pongo_stage3(bytes(pongo))

    def test_build_ibec_pongo_raw_layout_and_nops(self):
        pongo = bytearray(0x20000)
        pongo[STAGE3_PATCH_OFFSET:STAGE3_PATCH_OFFSET + len(STAGE3_ORIG_BYTES)] = STAGE3_ORIG_BYTES
        patched_pongo = patch_turdus_pongo_stage3(bytes(pongo))
        ibec_raw = b"HDR" + IBEC_MMU_LOOP_PATTERN + b"TAIL"
        combined = build_ibec_pongo_raw(ibec_raw, patched_pongo)
        self.assertTrue(combined.startswith(IBEC_PONGO_STUB))
        self.assertEqual(combined[len(IBEC_PONGO_STUB):PONGO_SLOT_OFFSET], b"\x00" * (PONGO_SLOT_OFFSET - len(IBEC_PONGO_STUB)))
        self.assertEqual(combined[PONGO_SLOT_OFFSET:PONGO_SLOT_OFFSET + len(patched_pongo)], patched_pongo)
        self.assertEqual(combined[IBEC_SLOT_OFFSET:], b"HDR" + (ARM64_NOP * 6) + b"TAIL")

        with self.assertRaisesRegex(PortError, "Expected 1"):
            build_ibec_pongo_raw(b"no pattern here", patched_pongo)

    def test_revert_sep_patches_restores_all_15_sites(self):
        # Map each VA to a non-overlapping synthetic offset
        va_to_off = {va: idx * 16 for idx, (va, _, _) in enumerate(SEP_REVERT_SITES)}
        wake = bytearray(len(SEP_REVERT_SITES) * 16)
        pristine = bytearray(len(SEP_REVERT_SITES) * 16)
        for va, patched_hex, orig_hex in SEP_REVERT_SITES:
            off = va_to_off[va]
            patched_b = bytes.fromhex(patched_hex)
            orig_b = bytes.fromhex(orig_hex)
            wake[off:off + len(patched_b)] = patched_b
            pristine[off:off + len(orig_b)] = orig_b
        count = revert_sep_patches(wake, bytes(pristine), va_to_off.__getitem__)
        self.assertEqual(count, 15)
        self.assertEqual(bytes(wake), bytes(pristine))

        wake[0] ^= 0xFF
        with self.assertRaisesRegex(PortError, "Unexpected wakefix bytes"):
            revert_sep_patches(wake, bytes(pristine), va_to_off.__getitem__)

    def test_prepare_and_boot_real_sep_mocked(self):
        with tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()):
            p = self.make_project(temp)
            ticket = pack(0x30, pack(0x16, b"IM4M"))
            ios16 = p.output / "ios16"
            ios16.mkdir(parents=True)
            (ios16 / "build.im4m").write_bytes(ticket)
            for name, fourcc, body in (
                ("iBSS", b"ibss", b"ibss-raw"),
                ("iBEC", b"ibec", b"AAA" + IBEC_MMU_LOOP_PATTERN + b"BBB"),
                ("devicetree", b"dtre", b"dtre-raw"),
                ("trustcache", b"trst", b"trst-raw"),
                ("sep", b"sepi", b"stock-sep-raw"),
            ):
                pl = pack(0x30, pack(0x16, b"IM4P") + pack(0x16, fourcc) + pack(0x04, body))
                (ios16 / f"{name}.img4").write_bytes(wrap(pl, ticket))

            va_to_off = {va: idx * 16 for idx, (va, _, _) in enumerate(SEP_REVERT_SITES)}
            wake = bytearray(len(SEP_REVERT_SITES) * 16)
            pristine = bytearray(len(SEP_REVERT_SITES) * 16)
            for va, patched_hex, orig_hex in SEP_REVERT_SITES:
                off = va_to_off[va]
                wake[off:off + len(bytes.fromhex(patched_hex))] = bytes.fromhex(patched_hex)
                pristine[off:off + len(bytes.fromhex(orig_hex))] = bytes.fromhex(orig_hex)

            wake_path = p.work / "hc3-bb-ice16-wakefix/kernelcache.raw"
            wake_path.parent.mkdir(parents=True)
            wake_path.write_bytes(wake)
            pristine_path = p.work / "kernel-inputs/ipad_target/kernel.research.raw"
            pristine_path.parent.mkdir(parents=True)
            pristine_path.write_bytes(pristine)

            inputs = Path(temp) / "inputs"
            inputs.mkdir()
            pongo_in = inputs / "mod_6.bin"
            pongo_buf = bytearray(238128)
            pongo_buf[STAGE3_PATCH_OFFSET:STAGE3_PATCH_OFFSET + len(STAGE3_ORIG_BYTES)] = STAGE3_ORIG_BYTES
            pongo_in.write_bytes(pongo_buf)
            sep_mod_in = inputs / "mod_7.bin"
            sep_mod_in.write_bytes(b"SEPRACER_MODULE")
            sep16_in = inputs / "sep16.im4p"
            sep16_in.write_bytes(b"SEP16_PAYLOAD")

            p.tool = Mock(side_effect=lambda name: name)

            def fake_run(args, **kwargs):
                if args[0] == "img4":
                    src, dst = Path(args[2]), Path(args[4])
                    if "-A" in args:
                        t_idx = args.index("-T") + 1
                        fourcc = args[t_idx].encode("ascii")
                        pl = pack(0x30, pack(0x16, b"IM4P") + pack(0x16, fourcc) + pack(0x04, src.read_bytes()))
                        dst.write_bytes(wrap(pl, ticket))
                    else:
                        from iphone7_port.img4 import children
                        dst.write_bytes(children(split_image(src.read_bytes())[0])[-1][1])

            p.run = Mock(side_effect=fake_run)

            class FakeKC:
                def __init__(self, path: Path):
                    self.data = path.read_bytes()

                def offset(self, va: int) -> int:
                    return va_to_off[va]

            with patch("iphone7_port.real_sep.KC", FakeKC):
                receipt = prepare_real_sep(
                    p,
                    pongo_bin=pongo_in,
                    sep_module=sep_mod_in,
                    sep16_im4p=sep16_in,
                )

            self.assertEqual(receipt["reverted_sites"], 15)
            out_dir = p.work / "real-sep-16"
            self.assertEqual(im4p_type(split_image((out_dir / "iBEC-pongo-turdus.img4").read_bytes())[0]), "ibec")
            self.assertEqual(im4p_type(split_image((out_dir / "kernelcache.img4").read_bytes())[0]), "rkrn")
            self.assertEqual((out_dir / "kernelcache.raw").read_bytes(), bytes(pristine))

            p.run.reset_mock()
            cmds = []
            uploads = []
            with patch("iphone7_port.real_sep.require_confirmed"), \
                 patch("iphone7_port.real_sep.confirm_action"), \
                 patch("iphone7_port.real_sep.query_device", return_value={"ECID": "0x1234", "MODE": "DFU"}), \
                 patch("iphone7_port.real_sep.time.sleep"), \
                 patch("iphone7_port.real_sep.load_libusb", return_value=Mock()), \
                 patch("iphone7_port.real_sep.open_pongo", return_value=(Mock(), Mock())), \
                 patch("iphone7_port.real_sep.close_pongo"), \
                 patch("iphone7_port.real_sep.pongo_drain", return_value=""), \
                 patch("iphone7_port.real_sep.pongo_upload", side_effect=lambda _l, _h, d: uploads.append(d)), \
                 patch("iphone7_port.real_sep.pongo_cmd", side_effect=lambda _l, _h, c, **kw: cmds.append((c, kw.get("wait_after", True))) or "ok"):
                boot_real_sep(p)

            irec = [c.args[0][3:] for c in p.run.call_args_list if c.args[0][0] == "irecovery"]
            self.assertEqual(irec, [
                ["-f", str(ios16 / "iBSS.img4")],
                ["-f", str(out_dir / "iBEC-pongo-turdus.img4")],
                ["-c", "go"],
                ["-f", str(ios16 / "devicetree.img4")],
                ["-c", "devicetree"],
                ["-f", str(ios16 / "trustcache.img4")],
                ["-c", "firmware"],
                ["-f", str(out_dir / "kernelcache.img4")],
                ["-c", "bootx"],
            ])
            self.assertEqual(len(uploads), 3)
            self.assertEqual(uploads[0], b"SEPRACER_MODULE")
            self.assertEqual(uploads[1], (ios16 / "sep.img4").read_bytes())
            self.assertEqual(uploads[2], b"SEP16_PAYLOAD")
            self.assertEqual(cmds, [
                ("modload", True),
                ("sep sepfw", True),
                ("sep payload", True),
                ("sep sep_flag 0x12", True),
                ("sep pwn", True),
                ("xfb", True),
                ("bootux", False),
            ])

    def test_boot_real_sep_uses_turdusra1n_preboot_when_staged(self):
        with tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()):
            p = self.make_project(temp)
            out_dir = p.work / "real-sep-16"
            out_dir.mkdir(parents=True)
            (out_dir / "receipt.json").write_text('{"schema": 1}\n')
            (out_dir / "turdusra1n").write_bytes(b"ELF")
            (out_dir / "iBoot-preboot-ibss.img4").write_bytes(b"IBOOT")
            (out_dir / "sep-firmware.j71b.RELEASE.im4p").write_bytes(b"SEP16")
            ios16 = p.output / "ios16"
            ios16.mkdir(parents=True)
            (ios16 / "sep.img4").write_bytes(b"SEP1588")
            p.run = Mock()
            cmds = []
            with patch("iphone7_port.real_sep.require_confirmed"), \
                 patch("iphone7_port.real_sep.confirm_action"), \
                 patch("iphone7_port.real_sep.query_device", return_value={"ECID": "0x1234", "MODE": "DFU"}), \
                 patch("iphone7_port.real_sep.load_libusb", return_value=Mock()), \
                 patch("iphone7_port.real_sep.open_pongo", return_value=(Mock(), Mock())), \
                 patch("iphone7_port.real_sep.close_pongo"), \
                 patch("iphone7_port.real_sep.pongo_drain", return_value=""), \
                 patch("iphone7_port.real_sep.pongo_cmd", side_effect=lambda _l, _h, c, **kw: cmds.append((c, kw.get("wait_after", True))) or "ok"):
                boot_real_sep(p)
            p.run.assert_called_once()
            args = p.run.call_args.args[0]
            self.assertEqual(args[0], str(out_dir / "turdusra1n"))
            self.assertIn("-X", args)
            self.assertEqual(cmds[0][0].split()[0], "xargs")
            self.assertEqual(cmds[1], ("xfb", True))
            self.assertEqual(cmds[2], ("bootux", False))

    def test_cli_dispatches_real_sep_commands(self):
        with tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()):
            p = self.make_project(temp)
            with patch("iphone7_port.cli.prepare_real_sep") as prep, \
                 patch("iphone7_port.cli.boot_real_sep") as boot_fn:
                self.assertEqual(main(["--project", str(p.root), "prepare-real-sep"]), 0)
                prep.assert_called_once()
                self.assertEqual(main(["--project", str(p.root), "boot-real-sep"]), 0)
                boot_fn.assert_called_once()


if __name__ == "__main__":
    unittest.main()
