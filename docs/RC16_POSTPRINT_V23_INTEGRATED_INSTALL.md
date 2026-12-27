# RC16 postprint v2.3 — integrated SAVE_CONFIG-safe installer candidate

**28 December 2026: independently versioned SOURCE/CI candidate.** Printer last VERIFIED live with Klipper ready, heater_bed.control loaded, original AutoXY gate + protected handoff loaded; optional postprint absent. Recovery private receipt `20261227T122557-20d2acea373e3e95` concluded ORIGINAL_HASHES_VERIFIED and ORIGINAL_RUNTIME_VERIFIED. Owner need not restart or reinstall old versions.

## Why v2.3 is necessary

The v2.2 installer bundled the earlier `src/auto_xy_postprint_file_adapter_rc16.py` implementation which appended the postprint include AFTER any trailing Klipper generated `#*# <--- SAVE_CONFIG --->` data. That can invalidate the saved heater-bed PID `control` settings. A separate source-only fix merged as PR55, but old v2.2 is an IMMUTABLE standalone downloaded file and was not changed by the GitHub merge. The actual owner saw the missing-control Klipper shutdown; historical cause is consistent but exact failed config no longer exists. Never run the suspended PR40/v2/v2.1/v2.2 scripts.

## v2.3 integrated release boundaries

New `scripts/rc16_postprint_supervised_v23.py` rebuilds a single-file Python3.9 installer bundle from exact `main` reviewed revision `6e843f5d28dff7f460985fbf09df96eba9411bf6`, with six independently Git-blob-pinned runtime modules, INCLUDING the PR55 corrected SAVE_CONFIG-preserving source adapter. Ten approved optional postprint files remain pinned to the prior immutable reviewed release commit, with SHA validation. New include is inserted before the single exact Klipper autosave header, preserving the entire saved PID/probe offset block byte-for-byte, or appended only when the file has no SAVE_CONFIG header. Malformed trailers/duplicate includes are refused.

Normal install still checks the exact original 5 source hashes, original protected SD/resume/VAOC/print state, and requires owner acknowledgement that no other prints start during installation. An actual interactive SSH terminal and successful `sudo -v` must be present BEFORE any source backup/mutation. Real restart calls `sudo systemctl restart klipper` with terminal password prompt supported (NOT `sudo -n`), and startup acceptance requires a NEW stable Klipper service incarnation plus loaded original guards, postprint healthy native CANCEL_PRINT interposer, and NEXT OFF. New source files, config and private backups are file-hash-verified. Failures restore original files/modes and distinguish `ORIGINAL_HASHES_VERIFIED` from actual runtime readiness. Manual private-receipt rollback is independently authenticated and does not overwrite owner-edited files.

## Dedicated integrated negative tests

`tests/test_rc16_postprint_supervised_v23_integration.py` runs the *actual v2.3 embedded* installer module in disposable source directory trees using real reviewed source bytes, mock Moonraker and fake interactive sudo/systemd; it checks explicit sudo -v, passwordless/no-TTY refusals, exact `sudo systemctl restart klipper` argv, failed source/generation recovery, and for a fixture containing `#*# [heater_bed]`, `#*# control = pid`, saved Kp/Ki/Kd and probe `z_offset`, asserts the entire autosave block survives exact file install and receipt rollback unchanged. Original saved-nozzle-offset sidecar is unchanged.

CI/merge must be completed before publishing any owner download or installation command; the independent RC16 development workflow remains unsuccessfully configured and must not be claimed passing. No printer testing has occurred for v2.3. Owners remain solely responsible for preventing new print starts in the maintenance window and physically qualifying postprint nozzle movement; no exclusive software maintenance lock required.

## Owner-facing command sequence AFTER source qualification

## PR #56 merged — source-pinned first supervised verification

Reviewed head `84ec164d3a9735ea98de193453c88152c0e22a4c` passed **944 automated tests executed, 5 skipped, zero failures** (RC15 offline review workflow 52110110416, job 161130896753); PR #56 merged to immutable main Git SHA `81f2558ab583405eb3c5f4a78120f8bee854bf0a`. The versioned v2.3 standalone source Git blob is `6e54d1538c2a414334f370d2748ccca2d8209297`. The separate RC16 development workflow remains unsuccessful; these are offline source/filesystem + fake Klipper/systemd tests, NOT physical printer verification.

**Read-only download and check FIRST (no printer writes, sudo password prompt or restart):**

```bash
REV=81f2558ab583405eb3c5f4a78120f8bee854bf0a
mkdir -p /home/pi/AutoXY_Diagnostics
curl -fL --retry 3 \
  "https://raw.githubusercontent.com/peteoak/ratos-vaoc-auto-xy/$REV/scripts/rc16_postprint_supervised_v23.py" \
  -o /home/pi/AutoXY_Diagnostics/rc16_postprint_supervised_v23.py
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_supervised_v23.py check
```

Required preflight: `READY_FOR_OPERATOR_SUPERVISED_INSTALL`, `ORIGINAL_RC16_IDLE_READY`, five approved original source hashes, `interactive_sudo_authorization_required_at_install=true`. A successful check does NOT change printer files and does not prove actual Klipper startup or camera behavior.

**ONLY after preflight passes and owner ensures NO new print starts throughout installation, supervised v2.3 install:**

```bash
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_supervised_v23.py install \
  --ack-idle-maintenance-window --ack-supervised-postprint
```

The process requires a real interactive SSH terminal, prompts for the owner's sudo password via `sudo -v` if needed, and uses `sudo systemctl restart klipper` without `-n`. The password is not collected in receipts or chat. A successful install must report `NEW_RUNTIME_VERIFIED` and private `phase_receipt.json` path. No opt-in postprint motion is enabled automatically.

**Verify loaded protected startup after install:**

```bash
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_supervised_v23.py status
```

Expected `POSTPRINT_RUNTIME_GUARDS_VERIFIED`. If the installer or status reports failure, or Klipper fails to start/heater_bed.control is missing, DO NOT print, DO NOT issue `SAVE_CONFIG` and do NOT rerun the installer. Report exact result and private receipt path for safe source/runtime recovery analysis.

**Explicit receipt rollback only if needed**, using the exact new private receipt path and owner-maintained physically idle condition:

```bash
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_supervised_v23.py rollback \
  --ack-idle-maintenance-window \
  --receipt /home/pi/AutoXY_Postprint_RC16_Backups/ACTUAL_RECEIPT_DIRECTORY/phase_receipt.json
```

`--ack-offline-recovery` is reserved for an unqueryable or broken runtime when the owner has independently verified the printer is physically idle, and does not bypass known active print, virtual-SD or native VAOC. After success, postprint native motion still requires a separate **single selected safe two-tool print supervised by the owner**, with finished part/tool clearance verified before enabling next-print diagnostic. Earlier PR40/v2/v2.1/v2.2 installers remain suspended.
