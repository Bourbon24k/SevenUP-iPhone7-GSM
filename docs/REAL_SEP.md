# Real iOS 16.1 SEP Boot (`blackbird` / `sep_racer` + `j71b` SEP)

Experimental branch of SevenUP for **iPhone 7 GSM (`iPhone9,3` / `D101AP`, A10 `0x8010`)** that boots **iOS 16.1 (20B82)** with a **real iOS 16.1 SEP (`sep-firmware.j71b.RELEASE.im4p`)** via `turdusra1n` (`libciderra1n` + `blackbird` / `sep_racer`) and PongoOS USB (`bootux`).

> [!IMPORTANT]
> **Trade-off verified on physical `iPhone9,3` hardware:**
> - **Working:** Device Passcode (lock/unlock, Settings → Passcode), iOS 16.1 SpringBoard, Intel XMM7360 (`ICE16`) baseband/cellular, volume buttons, standby backlight shutoff (`LM3539`), existing `/dev/disk1s8` rootfs & `/dev/disk1s2` data preserved without wipe.
> - **Not working:** Physical **Home button** and **Touch ID** (displays *"Unable to Activate Touch ID on this iPhone"* / AssistiveTouch fallback). `sep-firmware.j71b.RELEASE.im4p` (iPad 6) only includes Touch ID Gen 1 support inside SEPOS and cannot authenticate iPhone 7's Mesa Gen 2 / Homer sensor (`AppleMesaSEPDriver`: `_sensorErrorCounter:101, state:7, _seaCookie:0`).

---

## Architecture & How It Works

1. **Kernel preparation (`prepare-real-sep`):**
   - Starts from the verified `D101AP` kernel (`ICE16` baseband + `LM3539` wakefix + `AppleHomerDriver`).
   - Reverts the 15 `15.8.8` SEP-downgrade patches (`AppleSEPCredentialManager` and `AppleSEPKeyStore` cmd 1 / 15 / 74 + `__DATA_CONST` descriptors) back to pristine iOS 16.1 bytes so the kernel speaks native iOS 16.1 SEP protocol.
   - Repacks as IM4P/IMG4 (`rkrn` for recovery, `krnl` for Preboot).
2. **Preboot staging (`/dev/disk1s6`):**
   - Because NAND `iBoot` loads boot images from Preboot (`dtre`, `trst`, `krnl`), `devicetree.img4` (`dtre`), `StaticTrustCache.img4` (`trst`), and `kernelcache` (`krnl`) are staged into `/private/preboot/<boot-manifest-hash>/` with `.1588.bak` backups preserved.
3. **SEP exploit + PongoOS boot (`boot-real-sep`):**
   - Runs `turdusra1n -t iBoot-preboot-ibss.img4 -i output/ios16/sep.img4 -p sep-firmware.j71b.RELEASE.im4p -X` (`--sep-exploit-only`, stopping before `kpf_tethered` so SevenUP's already-patched kernel is not re-patched).
   - Connects to PongoOS USB (`05ac:4141`), sets `xargs rd=disk1s8 cs_enforcement_disable=1 -v keepsyms=1`, runs `xfb`, and executes `bootux`.

---

## Usage

### 1. Prepare Real-SEP artifacts
```bash
./run.sh prepare-real-sep
```

### 2. Boot with Real 16.1 SEP (from fresh DFU)
> [!NOTE]
> Enter **fresh DFU** directly (do **not** run `gaster pwn` first; `turdusra1n` performs its own checkm8 exploit and rejects an already-pwned DFU state).

```bash
./run.sh boot-real-sep
```

### 3. Returning to standard `15.8.8` SEP (`gsm-d101ap` branch)
1. **Turn off Device Passcode** in iOS Settings *before* switching back.
2. Restore the Preboot `.1588.bak` backups (`devicetree.img4.1588.bak`, `StaticTrustCache.img4.1588.bak`) and remove the staged 16.1 `kernelcache` from `/private/preboot/<hash>/System/Library/Caches/com.apple.kernelcaches/`.
3. Boot normally with `./run.sh boot ios16` on the `gsm-d101ap` branch.

---

## Implementation & Tests

- [`src/iphone7_port/real_sep.py`](../src/iphone7_port/real_sep.py) — kernel 15-site SEP patch reversion, `prepare_real_sep`, PongoOS USB transport (`pongo_cmd`), and `boot_real_sep` (`turdusra1n -X` + `bootux`).
- [`src/iphone7_port/cli.py`](../src/iphone7_port/cli.py) — CLI subcommands `prepare-real-sep` and `boot-real-sep`.
- [`tests/test_real_sep.py`](../tests/test_real_sep.py) — unit tests covering kernel reversion, staging, `turdusra1n -X` Preboot path, fallback, and CLI dispatch.
