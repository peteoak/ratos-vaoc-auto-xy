# RC16 post-print: pre-print baseline versus measured final alignment

**31 December 2026 — one-file optional end-hook reporting update.**

The owner correctly observed that the protected pre-print AutoXY camera calibration ALREADY records a verified nozzle alignment reference as `gate.report['final_error_mm']`. The previous optional post-print report displayed only the second measurement and incorrectly implied that no pre-print reference was available. The first physical final-only post-print camera result at 22:48 was X=-0.00438 mm and Y=+0.00327 mm.

The now-tested end-hook report reads the **same already authenticated protected print's** `_start_report['final_error_mm']` (source `gate.report` with `mode='PRINT'` and approved native VAOC-exited status), retains the independent final-only camera XY and displays:

- **Pre XY:** the original final verified T1-vs-T0 camera error immediately prior to model printing, after any correction.
- **Final XY:** the two independent camera measurements made before the original native RatOS end-print park/M84.
- **Measured difference:** the component-wise `final XY - pre XY` in millimetres.
- **Reference validity:** when no intervening home/motor-disable was seen after verification, the same print's motor callbacks remained installed and current controller still has valid motor monitor, label as `SAME_MONITORED_HOMING_EPOCH` and save `drift_since_print_start_mm`. If a homing/motor event was recorded after camera verification but before model start, show the **numerical difference** while marking `HOMING_EPOCH_NOT_PROVEN` and `drift_since_print_start_mm=null`. This prevents a false thermal-drift conclusion while still showing the operator both real observations.

The print owner is responsible for physical finished-part clearance. No extra camera capture, VAOC motion, preprint calibration, forced rehome, motor enable/disable, correction or saved offset write is introduced. The native `END_PRINT` still runs untouched. A missing or malformed preprint value cannot make a correctly verified final-only measurement turn into NOT_RUN: the original successful console text remains unchanged, and the result includes `preprint_reference_available=false`. No prior print's alignment is ever reused. The one-shot Mainsail `AUTO_XY_POSTPRINT_NEXT_ON` button already supplies internal ACK=1.

## Upgrade approach

One-file adapter `src/auto_xy_postprint_operator_trial_rc16.py` only. Source-pinned script `scripts/rc16_postprint_prepost_xy_upgrade.py` accepts only exact installed PR67 addon Git blob 68509937a853da3c90598d09fbe69fa02cccf8a1 alongside exact PR68 corrected camera blob ea2930d7d49b3be44accadbe488c4616bb375f91 and exact remaining protected source hashes. It saves the single original addon privately, restarts Klipper interactively, verifies loaded protected runtime and rolls back to original on failures. This does not require re-downloading or replacing the camera, worker, gate, handoff, RatOS source or user configuration.

Use **the immutable merge commit** when PR is merged. Normal command sequence:

```bash
mkdir -p /home/pi/AutoXY_Diagnostics
REV=MERGED_COMMIT_SHA
curl -fL --retry 3 "https://raw.githubusercontent.com/peteoak/ratos-vaoc-auto-xy/$REV/scripts/rc16_postprint_prepost_xy_upgrade.py" -o /home/pi/AutoXY_Diagnostics/rc16_postprint_prepost_xy_upgrade.py
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_prepost_xy_upgrade.py check
# READY_FOR_PREPOST_XY_REPORT_UPGRADE
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_prepost_xy_upgrade.py install --ack-idle-maintenance-window
# NEW_RUNTIME_VERIFIED
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_prepost_xy_upgrade.py status
# PREPOST_XY_REPORT_RUNTIME_VERIFIED
```

Rollback requires the actual receipt path returned by the install command:

```bash
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_prepost_xy_upgrade.py rollback --ack-idle-maintenance-window --receipt /home/pi/AutoXY_Postprint_RC16_Backups/rc16-postprint-prepost-report-ACTUAL/receipt.json
```

These tests are **offline mocked tests**; real physical postprint *final-only* optical measurement was owner-confirmed on PR68, but the new combined pre/post display itself is not yet printer-verified. Do not claim printer has this reporting addon until owner verifies installation.
