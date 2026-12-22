# AutoXY RC16 — owner-supervised, opt-in post-print XY drift beta

> **23 December 2026 — DO NOT INSTALL OR RETRY THIS BETA.** The first live owner installation failed and its automatic rollback also refused. The prior installed/active state is currently UNKNOWN. Preserve backup `/home/pi/AutoXY_Postprint_RC16_Backups/20261222T223740-56390731516e/` and perform the read-only receipt audit in `scripts/rc16_postprint_failed_install_audit.py` before any further action. Old installer commands below are historical/disabled pending a corrected, printer-verified recovery and installer. Do not run an unattended print while the active protected gate and original source state are unverified. See `docs/CURRENT_STATUS.md` and `docs/DEVELOPMENT_HANDOVER.md` for the exact failure.



**Release status: installer suspended due to real printer rollback failure; live printer verification pending.** Do not claim automatic collision detection or physical qualification. The operator explicitly accepts responsibility for selecting safe finished objects and confirming complete native VAOC XYZ travel clearance. Software still requires trusted print file, no cancellation, good homing/motor enable, commissioned camera, temperature cap, unchanged offsets and no AutoXY fault.

## Compatibility

Target is the user's **exact five observed installed source hashes** gathered 22 Dec 2026. The release installer refuses every other version BEFORE modifying any file:

| Installed module | Approved SHA256 |
|---|---|
| `klipper/auto_xy_gate.py` | `6d792c1c350cfe90d9f1bc9f9ed04ac2d0488a690b604956897019f86c22b7d2` |
| `klipper/auto_xy_ratos_handoff_rc16.py` | `780eb319a5b8c7bc21df4732d745c7d93f91ba8d799356cc26f1c007793caa07` |
| `workers/rc16_prepare_worker.py` | `6dc982298f97dad7c2001afd8e62ff766789963d67ef2f4c5929a06ce5430341` |
| `vision/auto_xy_vision_worker.py` | `b7170ac13b941cb2a13785df8bf935fc2ba6a48d6c1d61b00d42cffce89ed925` |
| `vision/auto_xy_detector_rc16.py` | `533523b8fe57b5d7d875af18c342cdf976b1e561166f4be71c241ce90db19ff3` |

`/home/pi/auto_xy/klipper/auto_xy_gate_rc16.py` being absent is expected. The installed controller is `/home/pi/auto_xy/klipper/auto_xy_gate.py` and the installed motion-lab variant is NOT being used. Installed Python 3.9 is supported. No printer file is modified until the user explicitly executes the installer.

## Download, dry-run and supervised installation on idle printer

Use RatOS SSH, not a slicer G-code postprocessor. The installer uses one immutable GitHub commit and checks every downloaded blob against its source manifest. It creates a private local backup and will roll back if Klipper fails to start with the new extension. **Do not run while printing, paused, in VAOC, recovering from an AutoXY fault or with an uncertain tool position.**

```bash
REV=c07221738f9f1f7815a2c64e576c2b3d8c663fad
mkdir -p /home/pi/AutoXY_Diagnostics
curl -fL --retry 3 \
  "https://raw.githubusercontent.com/peteoak/ratos-vaoc-auto-xy/$REV/scripts/rc16_postprint_supervised_install.py" \
  -o /home/pi/AutoXY_Diagnostics/rc16_postprint_supervised_install.py
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_supervised_install.py check
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_supervised_install.py install --ack-supervised
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_supervised_install.py status
```

The `install` command modifies the postprint-aware handoff/prepare worker, installs private postprint modules and a single new Klipper extra symlink, adds a small configuration include to `printer.cfg`, restarts Klipper and checks that the guarded handoff and cancellation wrapper are loaded. It **does not** move the printer, take camera images, change persisted XY/Z offsets, manipulate save_variables, or alter your commissioning/photos. If installation fails, the script attempts to restore all original files and restart Klipper. The backup/receipt remains on the Pi under `/home/pi/AutoXY_Postprint_RC16_Backups/` (contains private printer.cfg; never publish it to GitHub).

## Operating controls

The Mainsail macro panel will show:

- **`AUTO_XY_POSTPRINT_NEXT_ON`** — only before selecting the next print. Explicit one-print confirmation that you've assessed the completed object's full VAOC route. Does not stay on after the print, cancel, restart or skip.
- **`AUTO_XY_POSTPRINT_NEXT_OFF`** — disarms; even when the protected file was already sealed, the normal native RatOS end remains callable. Doesn't enable/disable ordinary pre-print AutoXY.
- **`AUTO_XY_POSTPRINT_STATUS`** — displays one-print state, cancel-entry interposer health and last result. No movement.

Only a protected independent IDEX print with T0/T1 tool changes is eligible. A single-tool, COPY or MIRROR print consumes the one-use request without changing its native RatOS processing. The print still fresh-homes/heats, performs original AutoXY verification and corrections before printing. The new feature never reuses a previous print's alignment.

At the *actual* final generated-file terminal, a bound one-use command enters normal RatOS END_PRINT. Following native heater-off, retract and Z lift, and before RatOS prints `Done :)` / disables IDEX motors, the addon waits bounded time for the existing safe camera temperature, then uses existing `_VAOC_START` and **two** T0/T1/T0 measurements with **12 unique camera photos**. It computes signed XY error and drift against the pre-print verified baseline, classifying within ±0.030mm absolute and ≤0.015mm independent-repeatability limits. It never calls `_VAOC_SET_TOOL`, `SAVE_VARIABLE`, offset correction or automatic retry.

The report is printed before RatOS's native completion message. On a camera detection or thermal failure it reports NOT_RUN and permits native END_PRINT to continue. **If VAOC pose becomes uncertain, do not assume cleanup movement is safe; an operator may need to recover it manually.** Native CANCEL_PRINT calls END_PRINT, so successful origin is protected by the generated-file nonce and early cancellation invalidation; there is no unconditional post-check from generic END_PRINT.

## First supervised live test (owner decides object clearance)

Verify the printer is idle and first run `AUTO_XY_POSTPRINT_STATUS`: next print OFF, hook installed and cancel guard healthy. Choose a **low, unobstructed, two-tool independent** object where you personally judge the full `_VAOC_START/_VAOC_LOAD_TOOL/_VAOC_END` XY/Z path safe for the finished model. Check both nozzles are free of ooze; there must be no other loose items on the bed. Then run `AUTO_XY_POSTPRINT_NEXT_ON`, confirm status, start the original file in Mainsail, watch pre-print AutoXY, and supervise the end-of-print cooling/camera moves. You may stop/cancel if anything looks wrong; if a genuine hardware collision/emergency is imminent use the machine emergency-stop procedure. **Do not depend on a software status check to stop a physical collision in time.**

Verify that 12 photo JPEGs and a postprint report appear in a new `*_postprint_*` folder, review two signed readings and drift, and verify normal RatOS end heating/parking/motor disable afterward. Re-run `AUTO_XY_POSTPRINT_STATUS`: NEXT OFF. For a later single-tool print verify no postprint camera movement occurs. A physical pass remains *unconfirmed* until the owner reports the result; offline tests only simulate Klipper and image IO.

## Rollback

Install prints the exact on-Pi receipt path, e.g. `/home/pi/AutoXY_Postprint_RC16_Backups/<timestamp>/receipt.json`. To roll back, stop any current print, exit VAOC and verify idle, then:

```bash
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_supervised_install.py \
  rollback --receipt /home/pi/AutoXY_Postprint_RC16_Backups/ACTUAL_RECEIPT_DIRECTORY/receipt.json
```

If Klipper cannot start and Moonraker no longer answers (only then, after operator verifies no physical movement/print is ongoing), append `--offline-rollback`. The rollback refuses changed or unexpected files rather than overwriting local edits and restores exact original controller/handoff/worker/printer.cfg. A Klipper service restart follows. All owner commissioning, offsets, camera originals and saved calibration data remain untouched.

## Evidence and open physical limits

CI executes synthetic tests, not printer movements. Source checks, authenticated terminal origin, snapshot/ motor guards, 12 JPEG SHA proofs, no-write and rollback logic have offline regression coverage. Actual RatOS hook scheduling, native VAOC approach clearance and collision safety, calibration image success, cancellation/firmware behaviour during reactor yields, thermal times and end-of-print console timing still require owner-supervised machine tests. Initial operation may report NOT_RUN conservatively. Do not describe an offline pass as a physically verified installation or reliable production end-check.
