"""Transplant iPhone 7 GSM (D101AP / Intel XMM7360 ICE16) baseband drivers into iOS 16.1."""

import struct
from pathlib import Path
from .kc import KC
from .kernel_transplant import apply as transplant, fast_symbols, owner_ranges, owner, xml_replace_entry
from .kernel_chestnut import relocations, commands
from .kernel_walk import walk

D101_BINDINGS = {
    0xfffffff005964608: 0xfffffff005836224,  # AppleARMPlatform
    0xfffffff00598deb0: 0xfffffff005862d3c,  # AppleARMPlatform
    0xfffffff0065f00d0: 0xfffffff00636f1f8,  # AppleEmbeddedPCIE
}

ICECONTROL_EXTRA_BINDINGS = {
    # 17 __TEXT_EXEC functions in AppleBasebandPCI (matched by masked instruction signature + delta)
    0xfffffff00674bee8: 0xfffffff006527f68,
    0xfffffff00674c504: 0xfffffff006528584,
    0xfffffff00674de04: 0xfffffff006529e84,
    0xfffffff00674de54: 0xfffffff006529ed4,
    0xfffffff00674e4b0: 0xfffffff00652a530,
    0xfffffff006753688: 0xfffffff00652f738,
    0xfffffff0067536b0: 0xfffffff00652f760,
    0xfffffff006755ed0: 0xfffffff006531ff0,
    0xfffffff00675a394: 0xfffffff00653649c,
    0xfffffff00675edb4: 0xfffffff00653ae20,
    0xfffffff00676dbac: 0xfffffff006549c80,
    0xfffffff00676df28: 0xfffffff00654a020,
    0xfffffff00676e21c: 0xfffffff00654a314,
    0xfffffff00676e2d4: 0xfffffff00654a3cc,
    0xfffffff00676eafc: 0xfffffff00654abf4,
    0xfffffff00676ec20: 0xfffffff00654ad20,
    0xfffffff0067708c4: 0xfffffff00654c9d8,
    # 5 __DATA_CONST OSMetaClass descriptors in AppleBasebandPCI
    0xfffffff006f45cf8: 0xfffffff006f18080,  # AppleBasebandPCIRequest
    0xfffffff006f46860: 0xfffffff006f18be8,  # AppleBasebandPCIMemoryCommandPool
    0xfffffff006f469e8: 0xfffffff006f18d70,  # AppleBasebandPCIMemoryCommand
    0xfffffff006f47d40: 0xfffffff006f1a0c8,  # AppleBasebandPCIControl
    0xfffffff006f50800: 0xfffffff006f22b68,  # AppleBasebandPCIIOCommand
    # 7 __DATA globals/OSMetaClass in AppleBasebandPCI (verified 0-offset shift from __DATA base)
    0xfffffff007ae07a0: 0xfffffff007b93ee0,
    0xfffffff007ae09f0: 0xfffffff007b94130,
    0xfffffff007ae0a00: 0xfffffff007b94140,
    0xfffffff007ae0a10: 0xfffffff007b94150,
    0xfffffff007ae0a80: 0xfffffff007b941c0,
    0xfffffff007ae0b58: 0xfffffff007b94298,
    0xfffffff007ae0b80: 0xfffffff007b942c0,
}


def _find_vtables(kc, kext):
    s = next(x for x in kc.ksegments(kext) if x['name'] == '__DATA_CONST')
    sec = next(t for t in s['sections'] if t['name'] == '__const')
    base, size = sec['addr'], sec['size']
    qs = struct.unpack(f'<{size // 8}Q', kc.read(base, size))
    vts = []
    i = 0
    while i < len(qs) - 4:
        if qs[i] == 0 and qs[i + 1] == 0 and qs[i + 2] >= 0xfffffff000000000:
            j = i + 2
            while j < len(qs) and qs[j] >= 0xfffffff000000000:
                j += 1
            if j - (i + 2) >= 10:
                vts.append((base + (i + 2) * 8, qs[i + 2:j]))
            i = j
        else:
            i += 1
    return vts


def build_icecontrol_bindings(kc16, kc15):
    r15 = owner_ranges(kc15)
    mapping = {}
    bp15 = _find_vtables(kc15, 'com.apple.driver.AppleBasebandPCI')
    bp16 = _find_vtables(kc16, 'com.apple.driver.AppleBasebandPCI')
    assert len(bp15) == len(bp16)
    for (a15, e15), (a16, e16) in zip(bp15, bp16):
        if len(e15) == len(e16):
            mapping[a15] = a16
            mapping[a15 - 16] = a16 - 16
            for v15, v16 in zip(e15, e16):
                if owner(r15, v15)[0] == 'com.apple.driver.AppleBasebandPCI':
                    mapping[v15] = v16
    mc15 = _find_vtables(kc15, 'com.apple.driver.AppleBasebandPCIMAVControl')
    mc16 = _find_vtables(kc16, 'com.apple.driver.AppleBasebandPCIMAVControl')
    for (_, e15), (_, e16) in zip(mc15, mc16):
        if len(e15) == len(e16):
            for v15, v16 in zip(e15, e16):
                if owner(r15, v15)[0] == 'com.apple.driver.AppleBasebandPCI':
                    mapping[v15] = v16
    mapping.update(ICECONTROL_EXTRA_BINDINGS)
    return mapping


def _expand_mavcontrol_data(src_path: Path, dst_path: Path, new_data_size: int = 0x1d30):
    """Reclaim 0x480 bytes of unused iPad-only AppleFirmwareKit __DATA right after MAVControl __DATA
    (allowing 4KB page-offset alignment for ICEControl __DATA -> zero __DATA ADRP veneers).
    Also disables iPad-only AppleAOPAudio & AppleFirmwareKit and Qualcomm MAVPDP personalities."""
    k = KC(src_path)
    out = bytearray(k.data)

    # 1. Verify AppleFirmwareKit __DATA immediately follows AppleBasebandPCIMAVControl __DATA
    mav_d = next(s for s in k.ksegments('com.apple.driver.AppleBasebandPCIMAVControl') if s['name'] == '__DATA')
    afk_d = next(s for s in k.ksegments('com.apple.driver.AppleFirmwareKit') if s['name'] == '__DATA')
    assert mav_d['addr'] + mav_d['size'] <= afk_d['addr']
    assert mav_d['addr'] + new_data_size <= afk_d['addr'] + afk_d['size']

    # 2. Expand MAVControl's __DATA (0x1d30) and __TEXT_EXEC (0x1c000 = uses 0xee0 free gap before AppleFirmwareKit)
    mav_head = k.kexts['com.apple.driver.AppleBasebandPCIMAVControl']['_PrelinkExecutableLoadAddr']
    for cmd, q, size in commands(k, mav_head):
        if cmd == 25:
            sname = k.data[q + 8:q + 24].split(b'\0')[0]
            if sname == b'__DATA':
                struct.pack_into('<Q', out, q + 32, new_data_size)
                struct.pack_into('<Q', out, q + 48, new_data_size)
            elif sname == b'__TEXT_EXEC':
                struct.pack_into('<Q', out, q + 32, 0x1c000)
                struct.pack_into('<Q', out, q + 48, 0x1c000)

    # 3. Shrink AppleFirmwareKit's __DATA start past mav_d['addr'] + new_data_size and retarget
    #    any dead AppleFirmwareKit internal pointers that pointed into the reclaimed prefix.
    new_afk_va = mav_d['addr'] + new_data_size
    shift = new_afk_va - afk_d['addr']
    afk_head = k.kexts['com.apple.driver.AppleFirmwareKit']['_PrelinkExecutableLoadAddr']
    for cmd, q, size in commands(k, afk_head):
        if cmd == 25 and k.data[q + 8:q + 24].split(b'\0')[0] == b'__DATA':
            new_sz = afk_d['size'] - shift
            struct.pack_into('<QQ', out, q + 24, new_afk_va, new_sz)
            struct.pack_into('<QQ', out, q + 40, new_afk_va - afk_head, new_sz)
            break
    kb, kr = relocations(k)
    for off in kr:
        a = kb + off
        v = struct.unpack('<Q', k.read(a, 8))[0]
        if afk_d['addr'] <= v < new_afk_va:
            struct.pack_into('<Q', out, k.offset(a), new_afk_va)

    # 4. Zero out IOKitPersonalities of unused iPad-only / Qualcomm-only kexts in PrelinkInfo XML
    #    so none of them ever match/load on iPhone 7, and drop MAVPDP's dep on MAVControl.
    dst_path.write_bytes(out)
    k_tmp = KC(dst_path)
    for unused in ('com.apple.driver.AppleAOPAudio', 'com.apple.driver.AppleFirmwareKit', 'com.apple.driver.AppleBasebandPCIMAVPDP'):
        e = dict(k_tmp.kexts[unused])
        e['IOKitPersonalities'] = {}
        if unused == 'com.apple.driver.AppleBasebandPCIMAVPDP':
            libs = dict(e.get('OSBundleLibraries', {}))
            libs.pop('com.apple.driver.AppleBasebandPCIMAVControl', None)
            e['OSBundleLibraries'] = libs
        xml, _ = xml_replace_entry(k_tmp, unused, e)
        pi = next(s for s in k_tmp.segments if s['name'] == '__PRELINK_INFO')
        assert len(xml) <= pi['size']
        off = k_tmp.offset(pi['addr'])
        out[off:off + pi['size']] = xml + bytes(pi['size'] - len(xml))
        dst_path.write_bytes(out)
        k_tmp = KC(dst_path)

    return k_tmp


def apply(source: Path, donor: Path, work: Path):
    work.mkdir(parents=True, exist_ok=True)

    # Step 1: Transplant AppleBasebandD101 into AppleBasebandN71
    s1_dir = work / 'step1_d101'
    s1_dir.mkdir(parents=True, exist_ok=True)
    _, rep1 = transplant(
        source, donor, s1_dir,
        'com.apple.driver.AppleBasebandN71',
        'com.apple.driver.AppleBasebandD101',
        b'\x1b[33mHMD:%.128s\x1b[0m\n\0',
        b'\x1b[33mHMD:%.128s\x1b[0m\n\0',
        private_bindings=D101_BINDINGS,
    )
    s1_raw = s1_dir / 'kernelcache.raw'

    # Step 2: Expand MAVControl __DATA by 0x90 bytes into disabled AppleFirmwareKit __DATA
    s2_prep = work / 'step2_prep.raw'
    kc16_prep = _expand_mavcontrol_data(s1_raw, s2_prep)
    kc15 = KC(donor)
    ice_bindings = build_icecontrol_bindings(kc16_prep, kc15)

    # Step 3: Transplant AppleBasebandPCIICEControl into AppleBasebandPCIMAVControl
    s3_dir = work / 'step3_icecontrol'
    s3_dir.mkdir(parents=True, exist_ok=True)
    raw, rep3 = transplant(
        s2_prep, donor, s3_dir,
        'com.apple.driver.AppleBasebandPCIMAVControl',
        'com.apple.driver.AppleBasebandPCIICEControl',
        b'\x1b[33mHMD:%.128s\x1b[0m\n\0',
        b'\x1b[33mHMD:%.128s\x1b[0m\n\0',
        private_bindings=ice_bindings,
    )

    out_path = work / 'kernelcache.raw'
    out_path.write_bytes(raw)
    v = KC(out_path)
    w = walk(v)
    assert 'com.apple.driver.AppleBasebandD101' in v.kexts
    assert 'com.apple.driver.AppleBasebandPCIICEControl' in v.kexts
    return raw, {'d101': rep1, 'icecontrol': rep3, 'walk_headers': len(w['headers'])}
