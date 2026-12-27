# AutoXY RC16 — NEW operator-supervised postprint v2 installer candidate

**27 December 2026.** This replaces the historically failed PR40 installer. The latter is permanently suspended; its old downloaded script must not be executed again. v2 is independently source pinned and offline-tested; it is NOT physically printer-verified until an owner reports an actual installation and supervised postprint camera test.

## Operator responsibility

The owner expressly takes responsibility for ensuring the printer is idle, no native VAOC run is active, and **NO OTHER PRINT STARTS between starting installation and its completion or rollback**. There is deliberately no software-enforced exclusive maintenance lock. The v2 CLI requires explicit `--ack-idle-maintenance-window` plus `--ack-supervised-postprint` when installing; it independently checks active Klipper status before downloads/backups and once more immediately before writing. The checks do not prevent an external application from starting a print between polls; only the operator can enforce the maintenance window. Never install or roll back while printing, paused or unsure whether another client will start a print.

## Safety and source pins

One new `scripts/rc16_postprint_supervised_v2.py` file contains the five verified source-only libraries bundled into its source, checked every invocation against original Git blob digests from immutable GitHub commit `31b95e8f6fad69f2932275c8cf7d9d1c03f15eae`. The original Python3.9 library code itself cannot secretly update without a bundle digest change.

Installing requires fresh HTTPS GET of exactly ten postprint candidate files from reviewed immutable GitHub commit `d6dad9f5858a8aa5e8b09a95ffbf5079a670621b`, with exact per-file Git blob digest check and no unexpected destination. Before any change, the printer must match the operator's five source SHA256 values and active verified RC16 SD/resume guards, native END_PRINT, no AutoXY fault or in-progress state, no active VAOC, no queued/paused virtual SD job, and Klipper ready. The sudo service restart policy check must explicitly pass.

Private originals (including printer.cfg) are copied unchanged with source modes into a 0700 directory under `/home/pi/AutoXY_Postprint_RC16_Backups/`; original snapshots and the **ten authenticated candidate source bytes** are stored locally mode 0600 BEFORE any printer file is replaced, allowing a future rollback without GitHub. The v2 installer only replaces two reviewed RC16 modules, adds approved postprint modules/config, appends one include, creates one trusted Klipper extra link, and restarts Klipper using a bounded `sudo -n systemctl restart klipper`. It never changes the original gate source, camera commissioning, saved XY/Z offsets, printer original G-code, heaters or motors.

A successful restart is not accepted unless Moonraker confirms original handoff enabled/armed and SD/resume APIs guarded, and new addon `ready_phase=HANDLERS_ARMED`, `hook_installed=true`, native CANCEL_PRINT early guard healthy, operator macros available, NEXT OFF, no active diagnostics and no owner clearance ACK. If any step fails, an independent hash-checked source restore is journalled as `ORIGINAL_SOURCES_RESTORED` before a bounded second Klipper restart. `ORIGINAL_RUNTIME_NOT_VERIFIED` is distinct if restored source is proven but restart/ready still fails.

## Intended supervised commands after release verification

**Source/CI qualified for a FIRST owner-supervised printer installation only, with physical testing still pending.** The download below is pinned to the reviewed and merged v2 installer. Do not execute the historical failed PR40 script.

```bash
REV=a4b2d3aa685eacd4e16464e4179ba477f3162c7a
mkdir -p /home/pi/AutoXY_Diagnostics
curl -fL --retry 3 \
  "https://raw.githubusercontent.com/peteoak/ratos-vaoc-auto-xy/$REV/scripts/rc16_postprint_supervised_v2.py" \
  -o /home/pi/AutoXY_Diagnostics/rc16_postprint_supervised_v2.py
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_supervised_v2.py check
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_supervised_v2.py install \
  --ack-idle-maintenance-window --ack-supervised-postprint
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_supervised_v2.py status
```

On successful install, preserve the printed full private `.../phase_receipt.json` path. Do not print immediately after installing unless all status guards report success. Use `AUTO_XY_POSTPRINT_STATUS` to confirm NEXT OFF. For one selected low-profile independent two-nozzle print, personally ensure the completed object cannot obstruct any native VAOC path, then invoke `AUTO_XY_POSTPRINT_NEXT_ON ACK=1` before starting the protected print. Supervise all end-of-print camera motion, check reported signed XY drift, observe normal native END_PRINT and motors-off completion; if nozzle collision is imminent, use the printer's emergency stop. This is physical commissioning, NOT an automatic collision-clearance guarantee.

## Recovery command after release qualification

With the printer kept idle by the operator, use the exact receipt path emitted by the v2 installer:

```bash
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_supervised_v2.py rollback \
  --ack-idle-maintenance-window \
  --receipt /home/pi/AutoXY_Postprint_RC16_Backups/ACTUAL_DIRECTORY/phase_receipt.json
```

Rollback loads locally cached candidate payloads verified against immutable Git blob pins, verifies the actual private original backups and every destination SHA before any source write, and restores source modes and contents, then restarts and verifies original active guarded RC16. If Moonraker/Klipper is unavailable or reports shutdown, the owner may separately add `--ack-offline-recovery` ONLY after verifying the printer is physically idle. Offline acknowledgement also permits manually restoring sources from a Klipper instance that reports `ready` but whose **optional addon/guard initialization is broken**, provided read-only status still proves print_stats idle, virtual-SD inactive, native VAOC inactive and handoff not busy. It cannot override a known active/paused printer or VAOC run. Rollback never uses the obsolete PR40 installer.

## Validation boundary

Automated CI uses actual original/candidate source bytes inside disposable temporary filesystems, a fake Moonraker status API, injected sudo restart success/failure, stale/suspect object states, previous source hashes, exact private-receipt recovery, unknown file/symlink and corrupt candidate tests. The user's printer has last been verified on original RC16 13/13 protections; this v2 installer and postprint test have **not** yet been run on the actual printer. Other RC16 development CI workflow failures must not be described as passing.
