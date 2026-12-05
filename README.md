<div align="center">

# SevenUP — iPhone 7 GSM (`iPhone9,3` / `D101AP`) — Real 16.1 SEP Branch

**iOS 16.1 (20B82) on iPhone 7 GSM with Real iOS 16.1 SEP (`j71b` + `blackbird`/`sep_racer`)**

[![Platform](https://img.shields.io/badge/Device-iPhone%207%20GSM%20(iPhone9%2C3%20%2F%20D101AP)-0A84FF?style=flat-square&logo=apple&logoColor=white)](#supported-configuration)
[![Target OS](https://img.shields.io/badge/Target-iOS%2016.1%20(20B82)-34C759?style=flat-square)](#supported-configuration)
[![SEP](https://img.shields.io/badge/SEP-Real%2016.1%20(j71b%20blackbird)-purple?style=flat-square)](docs/REAL_SEP.md)
[![Host](https://img.shields.io/badge/Host-macOS%20(Apple%20Silicon)-555555?style=flat-square&logo=apple&logoColor=white)](#host-requirements)
[![Tests](https://img.shields.io/badge/Unit%20Tests-121%20passing-brightgreen?style=flat-square)](#development--testing)
[![Status](https://img.shields.io/badge/Status-Experimental%20Real--SEP%20Branch-orange?style=flat-square)](#feature-matrix)

*Real-SEP branch of [SevenUP-iPhone7-GSM](https://github.com/Bourbon24k/SevenUP-iPhone7-GSM). Boots iOS 16.1 with real iOS 16.1 `j71b` SEP (`turdusra1n -X` + PongoOS `bootux`) for working **Device Passcode**, at the cost of physical Home button / Touch ID (iPad 6 SEP lacks Mesa Gen 2 / Homer support). See [**`docs/REAL_SEP.md`**](docs/REAL_SEP.md) for full details. For working physical Home button without passcode, use the `gsm-d101ap` / `main` branch.*

</div>

---

> [!WARNING]
> **Highly experimental — for personal research only, not daily driver use.**
> - Requires familiarity with DFU mode, checkm8, SSH ramdisks, APFS volumes, and IPSW restores.
> - **Tethered boot:** Every reboot or power loss requires a computer-assisted DFU boot.
> - **Do NOT set a device passcode** (including during Setup Assistant). Passcode creation (`KBChangeSystemNonSeSecret`) causes a hard hang with iOS 15.8.8 SEP.
> - **Shared Data volume:** iOS 16.1 boots from `/dev/disk1s8` while sharing `/dev/disk1s2` (Data). Do not boot back into stock iOS 15 after iOS 16 has migrated the Data volume — perform a clean DFU restore to return to stock iOS 15.8.8.

---

## Feature Matrix (Verified Live on `iPhone9,3` / `D101AP`)

| Component | Status | Notes |
| --- | :---: | --- |
| **Boot to SpringBoard (iOS 16.1 / 20B82)** | ✅ Working | Tethered checkm8 DFU boot from `/dev/disk1s8` |
| **Physical Home Button + Taptic Engine** | ❌ Blocked on `j71b` SEP | `j71b` (iPad 6) SEP lacks Mesa Gen 2 / Homer (`_sensorErrorCounter:101, state:7`); use `gsm-d101ap` branch for Home button |
| **Cellular / Mobile Network (GSM / LTE)** | ✅ Working | Intel XMM7360 `ICE16` baseband transplant (`6.03.02`, SIM `Ready`) |
| **Rear & Front Camera (Still Photos)** | ✅ Working | Use *Most Compatible* format (HEIF/AVE video encoding remains limited) |
| **Standby Screen Backlight Shutoff** | ✅ Working | `LM3539` full shutoff hook (`hc2_bl` on `AppleARMBacklight::updateParam`) |
| **Battery Health Percentage** | ✅ Working | Patched `BatteryUsageUI` (`scripts/patch_battery_health_ui.py`), no infinite spinner |
| **Native Phone & Calculator Apps** | ✅ Working | Extracted from iPhone 8 iOS 16.1 (`20B82`) + `trustcache.img4` + `lsd` rebuild |
| **Wi-Fi, Bluetooth, Audio, Touch** | ✅ Working | Standard hardware bringup |
| **Health App (`Health.app`)** | ❌ Not supported | Missing ~30 iPhone-only Health UI frameworks in iPadOS 16.1 `dyld_shared_cache` |
| **Device Passcode (Real 16.1 SEP)** | ✅ Working | Verified live with `turdusra1n -X` + `j71b` 16.1 SEP + PongoOS `bootux` (see [`docs/REAL_SEP.md`](docs/REAL_SEP.md)) |

---

## What's Added in This Fork

All technical details, memory addresses, and reproduction commands are documented in [**`docs/D101AP_PATCHES.md`**](docs/D101AP_PATCHES.md).

1. **`iPhone9,3` / `D101AP` (iPhone 7 GSM) Support**
   - Profile, firmware validation, device binding, and installer support for `D101AP` alongside `D10AP` (`profiles/d10-20b82.json`, `device.py`, `firmware.py`, `install.py`).
2. **Intel XMM7360 Baseband (`ICE16`) Kernel Transplant**
   - New module [`src/iphone7_port/kernel_baseband_ice.py`](src/iphone7_port/kernel_baseband_ice.py) transplanting `AppleBasebandPCIControl`, `AppleBasebandPCIPDP`, and `D101` platform bindings into iOS 16.1.
3. **Physical Home Button & Taptic Engine**
   - Extended [`resources/kernel/hc3_button_commands.c`](resources/kernel/hc3_button_commands.c) and [`src/iphone7_port/kernel_home_records.py`](src/iphone7_port/kernel_home_records.py) to activate `aop-button` (`0x28`/`0x24`), `aop-mesa` (`0x20`/`0x21`), and `AppleHomerDriver`.
4. **Standby Backlight Full Shutoff (`LM3539`)**
   - KASLR-safe `hc2_bl` hook on `AppleARMBacklight::updateParam` that calls `function-backlight_enable` when brightness transitions to/from `0`, eliminating the dim standby backlight glow.
5. **Battery Health UI Patch (`scripts/patch_battery_health_ui.py`)**
   - Reproducible patcher for `BatteryUsageUI` that removes the infinite spinner and `—` service-state mask while updating SHA-256 CodeDirectory page hashes.
6. **Native `MobilePhone.app` & `Calculator.app` + Trustcache Tool (`scripts/patch_trustcache_add.py`)**
   - Clean workflow for replacing broken App Store `WatchPlaceholder` stubs with native ARM64 iOS 16.1 (`20B82`) system apps from an iPhone 8 donor IPSW, updating `trustcache.img4`, and resetting `com.apple.LaunchServices-4031-v2.csstore`.
7. **SEP Compatibility Patches (Research-in-Progress)**
   - Aligns `AppleSEPCredentialManager` (`cmd 36 → 1`, `opcode 4` framing) and all 81 shared `AppleSEPKeyStore` commands (`0..80`, including `cmd 1`, `cmd 15`, `cmd 74` + `__DATA_CONST` descriptors) with iOS 15.7.9/15.8.8.

---

## Supported Configuration

| Component | Requirement |
| --- | --- |
| **Device** | iPhone 7 GSM (`iPhone9,3` / `D101AP`) or Global (`iPhone9,1` / `D10AP`), A10 Fusion |
| **Starting OS** | Freshly restored **iOS 15.8.8 (19H422)**, activated, **no passcode** |
| **Target OS** | **iOS 16.1 (20B82)** (using pinned `iPad7,5` / `J71b` rootfs + `iPhone10,1` / `iPhone10,4` donor for native Phone/Calculator) |
| **Host Machine** | **macOS** on Apple Silicon (Xcode Command Line Tools, Python 3.9+, `libimobiledevice` / `iproxy`) |

---

## Quick Start

### 1. Clone & Prepare Firmware Inputs

```bash
git clone https://github.com/Bourbon24k/SevenUP-iPhone7-GSM.git
cd SevenUP-iPhone7-GSM
```

Place the required stock IPSW files in `inputs/ipsw/` (see [`inputs/ipsw/README.md`](inputs/ipsw/README.md)).
No Apple firmware, tickets, or personal device files are included in this repository.

### 2. Run the SevenUP Pipeline

```bash
# 1. Verify host tools and IPSW checksums
./run.sh doctor
./run.sh confirm

# 2. Build bootstrap & SSH ramdisk, capture device tickets/resources
./run.sh build bootstrap
./run.sh boot bootstrap
./run.sh capture

# 3. Reconstruct patched iOS 16.1 kernel & boot chain
./run.sh build ios16-sshrd
./run.sh build ios16

# 4. Install iOS 16.1 rootfs onto /dev/disk1s8
./run.sh boot ios16-sshrd
./run.sh install rootfs
./run.sh install finalize

# 5. Boot iOS 16.1 (put device in DFU)
./run.sh boot ios16
```

### 3. Apply Post-Install Fixes (Optional, Recommended)

- **Battery Health UI (`BatteryUsageUI`):**
  ```bash
  python3 scripts/patch_battery_health_ui.py BatteryUsageUI.orig BatteryUsageUI.patched
  ```
- **Native `MobilePhone.app` & `Calculator.app`:**
  Extract both bundles from an iPhone 8 iOS 16.1 (`20B82`) rootfs, copy to `/Applications/` on `/dev/disk1s8`, add their Mach-O CDHashes via:
  ```bash
  python3 scripts/patch_trustcache_add.py <cdhash_1> <cdhash_2> ...
  ```
  and clear `com.apple.LaunchServices-4031-v2.csstore` in `ios16-sshrd`. Full step-by-step commands are in [`docs/D101AP_PATCHES.md`](docs/D101AP_PATCHES.md).

---

## Everyday Tethered Boot Commands

```bash
# Boot iOS 16.1 from DFU
./run.sh boot ios16

# Boot SSH ramdisk from DFU (for maintenance / backups)
./run.sh boot ios16-sshrd

# Connect to booted iOS 16.1 via SSH
./run.sh ssh --system
```

---

## Project Layout

```text
├── Darwin/                   # Host binaries & notices (upstream tools fetched on first use)
├── docs/
│   ├── D101AP_PATCHES.md     # Full technical guide for all iPhone 7 GSM patches
│   ├── KERNEL.md             # Kernel transplant & reconstruction pipeline
│   └── RELEASING.md          # Release qualification notes
├── profiles/
│   └── d10-20b82.json        # Device & firmware profile (D10AP + D101AP)
├── resources/
│   └── kernel/
│       └── hc3_button_commands.c  # Home button, Homer, ACM, SKS, and LM3539 backlight hooks
├── scripts/
│   ├── patch_battery_health_ui.py # BatteryUsageUI binary + CodeDirectory patcher
│   └── patch_trustcache_add.py    # trustcache.img4 CDHash appender + receipt updater
├── src/iphone7_port/
│   ├── kernel_baseband_ice.py     # Intel XMM7360 (ICE16) baseband driver transplant
│   ├── kernel_home_records.py     # Kernel hooks & SEP descriptor patches
│   └── ...                        # Boot, capture, install, and verification modules
└── tests/                    # 115 unit tests covering workflow, safety checks, and recipes
```

---

## Development & Testing

Run the full unit test suite (no device required):

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

---

## Credits & Licensing

- Upstream project: [**Jinketomy-Masheldia/SevenUP**](https://github.com/Jinketomy-Masheldia/SevenUP)
- Built with checkm8 / `gaster`, `irecovery`, `img4`, `iBoot64Patcher`, `KPlooshFinder`, and `libimobiledevice`.
- See [`LICENSE`](LICENSE) and [`Darwin/licenses/`](Darwin/licenses/) for licensing and third-party notices.
