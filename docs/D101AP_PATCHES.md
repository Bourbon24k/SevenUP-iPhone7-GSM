# SevenUP — iPhone 7 GSM (iPhone9,3 / D101AP) Patch Reference

Detailed technical reference for every hardware, kernel, and userspace patch added on top of upstream [SevenUP](https://github.com/Jinketomy-Masheldia/SevenUP) to bring **iOS 16.1 (20B82)** to daily-explorable hardware parity on **iPhone 7 GSM (`iPhone9,3` / `D101AP`)**.

---

## 1. Intel XMM7360 Baseband (`ICE16`) Transplant

- **Implementation:** [`src/iphone7_port/kernel_baseband_ice.py`](../src/iphone7_port/kernel_baseband_ice.py)
- **Target hardware:** Intel XMM7360 (`ICE16`) modem used in `iPhone9,3` (`D101AP`), baseband firmware `6.03.02`.
- **What it does:** Transplants the `D101AP` Intel baseband PCIe/control/PDP driver stack (`AppleBasebandPCIControl`, `AppleBasebandPCIPDP`, `D101` platform bindings) from the iPhone 7 donor kernelcache into the iOS 16.1 kernelcache, rebinding `__TEXT_EXEC` functions and `__DATA_CONST` `OSMetaClass` descriptors into iOS 16.1 `AppleBasebandPCI` / `AppleARMPlatform` / `AppleEmbeddedPCIE`.
- **Verified on device:** SIM detected (`Ready`), baseband `6.03.02` active, cellular/mobile network operational.

---

## 2. Physical Home Button & Taptic Engine Haptics

- **Implementation:**
  - [`resources/kernel/hc3_button_commands.c`](../resources/kernel/hc3_button_commands.c)
  - [`src/iphone7_port/kernel_home_records.py`](../src/iphone7_port/kernel_home_records.py)
- **What it does:**
  - Hooks `AppleSPU` short/long command paths (`aop-button`, `aop-mesa`, `turtle`), RX callbacks, and `AppleHomerDriver` (`hc2_homer`).
  - Activates the pressure-sensitive solid-state Home button on `aop-button` command `0x26` by issuing `0x28` (debug/enable) and `0x24` (activation byte `1`), and triggers `aop-mesa` init commands `0x20`/`0x21`.
  - Records diagnostic snapshots (`HC3Log_*`, `HC3Btn_Act`, `HC3Homer_Stats`, `HC3Rx_Last`) in IORegistry.
- **Verified on device:** Physical Home button press + Taptic Engine click feedback work reliably.
- **Note:** Avoid killing `lsd`, `backboardd`, or `SpringBoard` live over SSH while booted; doing so can interrupt the HID session until the next clean DFU boot.

---

## 3. Standby Screen Backlight Full Shutoff (`LM3539`)

- **Implementation:** `hc2_bl` in [`resources/kernel/hc3_button_commands.c`](../resources/kernel/hc3_button_commands.c) and hook registration in [`src/iphone7_port/kernel_home_records.py`](../src/iphone7_port/kernel_home_records.py).
- **Root cause:** When locking the screen (`brightness = 0`, `IOMFBBrightnessLevel = 0`), `AppleMobileADBE0` and `AppleARMBacklight` remained at `CurrentPowerState = 1`, leaving the `LM3539` backlight driver at `rawBrightness = 229` (`101 µA`) with a visible dim glow in the dark.
- **Fix:**
  - KASLR-safe kernel hook on `AppleARMBacklight::updateParam` (`0xfffffff00585c7c8`, trampoline at `CAVE + 0xfd0`).
  - Inspects the key/subkey strings safely (`ks[0] == 'b' && ks[1] == 'r'` for `"brightness"` and `vs[0] == 'v'` for `"value"`).
  - Computes `want = (c != 0) ? 1 : 0`; if `*(uint32_t*)(this + 0x168) != want`, updates the state and invokes `((AppleARMFunction*)[this + 0x110])->callFunction(&arg, 0, 0)` (`function-backlight_enable` → `AppleLMBacklight::backlightEnable`).
- **Verified on device:** Display backlight shuts off completely on lock and restores cleanly on wake.

---

## 4. Battery Health UI Fix (Percentage & Spinner)

- **Implementation:** [`scripts/patch_battery_health_ui.py`](../scripts/patch_battery_health_ui.py)
- **Target binary on device:** `/System/Library/PreferenceBundles/BatteryUsageUI.bundle/BatteryUsageUI` (iOS 16.1 `20B82`).
- **Patches applied:**
  | File Offset | Original | Patched | Effect |
  | --- | --- | --- | --- |
  | `0x29DBC` | `cbz w0, 0x29dd4` (`c0000034`) | `nop` (`1f2003d5`) | Skip `getManagementState == 0` unavailable check |
  | `0x29E0C` | `cset w0, eq` (`e0179f1a`) | `mov w0, #0` (`00008052`) | Skip `genuineBatteryStatus == -1` unavailable check |
  | `0x12790` | `b.ne 0x12930` (`010d0054`) | `b 0x12930` (`68000014`) | Bypass `—` dash for `Battery Service State == 5` and render real percentage |
- **Code signature:** Automatically recomputes SHA-256 CodeDirectory slots for pages `18` (`0x12000..0x13000`) and `41` (`0x29000..0x2a000`).

### How to apply
1. Boot into `ios16-sshrd` and mount `/dev/disk1s8` on `/mnt1`.
2. Copy `/mnt1/System/Library/PreferenceBundles/BatteryUsageUI.bundle/BatteryUsageUI` to your Mac and keep a `.orig` backup on the device.
3. Run:
   ```bash
   python3 scripts/patch_battery_health_ui.py BatteryUsageUI.orig BatteryUsageUI.patched
   ```
4. Copy `BatteryUsageUI.patched` back to `/mnt1/System/Library/PreferenceBundles/BatteryUsageUI.bundle/BatteryUsageUI`, `chmod 755`, unmount `/mnt1`, and boot iOS 16.1.
- **Verified on device:** Settings → Battery → Battery Health displays the real capacity percentage immediately without spinning forever.

---

## 5. Native `MobilePhone.app` & `Calculator.app` (from iPhone 8 iOS 16.1)

- **Root cause:** SevenUP's rootfs is built from **iPadOS 16.1 (`iPad7,5`)**, which does not include iPhone's `MobilePhone.app` or `Calculator.app`. Downloading them from the App Store installs tiny `WatchPlaceholder` stubs that freeze on a white screen.
- **Solution:**
  1. Mount an **iPhone 8 (`iPhone10,1` / `iPhone10,4`) iOS 16.1 (`20B82`)** rootfs DMG locally (read-only).
  2. Extract:
     - `/Applications/MobilePhone.app`
     - `/private/var/staged_system_apps/Calculator.app`
  3. (If an App Store stub of Calculator was previously installed) bump `Calculator.app/Info.plist` `CFBundleShortVersionString` / `CFBundleVersion` above the stub version and update CodeDirectory special slot `-1` (Info.plist SHA-256).
  4. Boot `ios16-sshrd`, mount `/dev/disk1s8` on `/mnt1`, copy both `.app` bundles into `/mnt1/Applications/`.
  5. Collect the 20-byte SHA-256 CDHashes of all Mach-O binaries inside both `.app` bundles (`codesign -dvvv <binary>`) and append them to `output/ios16/trustcache.img4`:
     ```bash
     python3 scripts/patch_trustcache_add.py <cdhash1> <cdhash2> ...
     ```
  6. Remove any stale App Store stub containers from `/mnt2/containers/Bundle/Application/` (after unlocking Data volume via `seputil --gigalocker-init` + `seputil --load` in `ios16-sshrd`), and move the stale LaunchServices cache out of the way so `lsd` rebuilds cleanly on next boot:
     ```sh
     # Inside ios16-sshrd with /dev/disk1s2 mounted on /mnt2:
     CDIR=$(dirname /mnt2/mobile/Containers/Data/InternalDaemon/*/Library/Caches/com.apple.LaunchServices-4031-v2.csstore)
     mkdir -p /mnt2/tmp/lsd_csstore_bak
     mv "$CDIR"/com.apple.LaunchServices-4031-v2.csstore /mnt2/tmp/lsd_csstore_bak/
     mv "$CDIR"/SystemDataOnly-com.apple.LaunchServices-4031-v2.csstore /mnt2/tmp/lsd_csstore_bak/
     ```
  7. Unmount and boot iOS 16.1 — `lsd` rebuilds its database automatically and registers both apps as `type=System` from `/Applications/`.
- **Why `Health.app` is not included:** iPadOS 16.1's `dyld_shared_cache` lacks ~30 iPhone-only Health UI private frameworks (`HealthArticlesGeneration.framework`, `HealthExperienceUI.framework`, etc.) because Apple only brought Health to iPad in iPadOS 17, and SevenUP disables `com.apple.healthd.plist`.

---

## 6. SEP / Passcode Compatibility Research (15.8.8 SEP on iOS 16.1)

- **Implemented kernel patches** in [`src/iphone7_port/kernel_home_records.py`](../src/iphone7_port/kernel_home_records.py):
  - `AppleSEPCredentialManager`: redirect `cmd 36` → `cmd 1`, downgrade `opcode 4` request/response framing from 16.1 enveloped format back to 15.6/15.8.8 raw format.
  - `AppleSEPKeyStore`:
    - `cmd 1` (`change_system_secret`): downgrade v2 (`0x98`) → v1 (`0x88`), omit v2-only `buf3`, shift output offset to `[sp, #0x94]` (`base + 0x84`).
    - `cmd 15`: force V2 legacy constructor (`0xd0`, ver `2`) instead of V3 (`0xf0`, ver `3`).
    - `cmd 74`: downgrade v1 → v0.
    - `__DATA_CONST` descriptor table entries for `cmd 1`, `cmd 15`, `cmd 74` aligned 1:1 with iOS 15.7.9/15.8.8 across all 81 shared commands (`0..80`).
- **Current status (Known Issue):**
  - Background SEP keystore commands (`8, 9, 16, 27, 34, 35, 69`) succeed (`ret = 0`).
  - **Setting a device passcode still triggers a hard hang** immediately after `keybagd` logs `KBisxARTBasedKeyBag: Result = 1` → `KBChangeSystemNonSeSecret: changing non-SE passcode single phase` (even without `debug=0x2014e` / `wdt=-1`, no `panic-full-*.ips` is produced).
  - **Do not configure a passcode** until the `KBChangeSystemNonSeSecret` / 15.8.8 SEP incompatibility is resolved.
