# RC16 PostPrint detailed T0/T1 positions and original optical origin

**1 January 2027 — source-tested reporting enhancement, not yet installed on printer.**

The user reports a real print at 23:43 with
`AutoXY postprint FINAL_ALIGNMENT_OUT_OF_TOLERANCE pre XY X=+0.00767 Y=+0.00433 mm; final XY X=+0.04942 Y=+0.00552 mm; difference (homing epoch unverified; NOT proven drift) X=+0.04175 Y=+0.00119 mm`.
These values are VERIFIED RELATIVE NOZZLE XY alignments, not individual tool camera positions. Do **not** invent T0/T1 absolute coordinates for that historical print. The user requests additional information: each T0 and T1 nozzle X/Y, displacement from its ORIGINAL preprint location, their XY separation and change during print.

## Coordinate definitions

The existing `src/auto_xy_gate.py:measure` captures three nozzle positions T0(start), T1 and T0(return), each from two independently accepted JPEG frames, and converts the relative image-centre displacement into nozzle error using the verified 2×2 camera transform. The postprint camera already captures two independent six-frame T0/T1/T0 cycles and verifies the SHA256, actual image file, order, tool identity, and timing.

- **Preprint original origin:** the authenticated same-print final verified T0 nozzle camera position, defined as optical X=0, Y=0 mm. This is NOT absolute toolhead machine XYZ and is NOT the fixed camera control-point X/Y in saved_variables.
- **Preprint T1:** actual final preprint T1 image centre relative to that preprint T0 origin, in mm, cross-checked against `report.final_error_mm`.
- **Postprint T0:** mean of the two independent accepted T0(start/return) centres across both postprint cycles, minus the preprint T0 origin, transformed from fixed camera pixels into mm.
- **Postprint T1:** mean of the two independently accepted T1 centres, minus the same original preprint T0 origin, transformed into mm.
- **T0 movement:** postprint T0 minus preprint T0=0. **T1 movement:** postprint T1 minus preprint T1. These may include homing reference change and are NOT automatically physical machine XY drift.
- **Relative nozzle alignment:** T1 minus T0 BEFORE and AFTER, plus `AFTER - BEFORE`. This is the primary XY alignment fault metric for the 23:43 out-of-tolerance case.

An accepted result is enhanced only if source image centres exist for the same print, preprint record `measurements[-1]` matches `final_error_mm`, all six accepted preprint capture names/tools are authenticated in the report, the fixed camera transform is nonsingular, the two postprint runs have verified SHA sets and order, and reconstructed preprint/postprint T1-T0 errors are each within 0.010 mm of the independently accepted optical numbers. Otherwise keep the previously working compact pre/final/delta output and report the same tolerance outcome — DO NOT invent positions or convert 'not available' into a false calibration failure.

This enhancement never changes the camera/VAOC movement sequence, actual offsets, correction algorithm, homing requirements, protected G-code start gates, original RatOS `END_PRINT`, motor-off, one-run Mainsail `AUTO_XY_POSTPRINT_NEXT_ON` macro or ACK.

## Example of enriched console output (ILLUSTRATIVE nozzle positions, not historical observed camera centres)

Suppose before print T0 camera is (640,480) px, T1 is (642.301,481.299) px, camera transform 300 px/mm; after print T0 is (641.2,479.4) px and T1 is (656.026,481.056) px. Then:

```text
AutoXY postprint FINAL_ALIGNMENT_OUT_OF_TOLERANCE
Camera position reference: PREPRINT T0 = X=0 Y=0 mm (optical XY origin, NOT machine XYZ).
BEFORE print: T0 X=+0.00000 Y=+0.00000 mm; T1 X=+0.00767 Y=+0.00433 mm
AFTER print:  T0 X=+0.00400 Y=-0.00200 mm; T1 X=+0.05342 Y=+0.00352 mm
T0 movement from original: X=+0.00400 Y=-0.00200 mm
T1 movement from original: X=+0.04575 Y=-0.00081 mm
T1 minus T0 nozzle offset: BEFORE X=+0.00767 Y=+0.00433 mm; AFTER X=+0.04942 Y=+0.00552 mm
T1/T0 alignment difference: X=+0.04175 Y=+0.00119 mm (homing epoch unverified; alignment difference NOT proven drift).
Normal RatOS END_PRINT follows.
```

Even when the previous homing epoch cannot be proven, raw camera positions can be compared in the stationary camera coordinate frame; **numerical** differences are not automatically printer thermal/mechanical drift.

## Deployment and rollback

The pinned `scripts/rc16_postprint_detailed_xy_upgrade.py` updates ONLY three optional Klipper modules:
`klipper/auto_xy_postprint_rc16.py`,
`klipper/auto_xy_postprint_final_only_camera_rc16.py`, and
`klipper/auto_xy_postprint_final_only_report_rc16.py`.

It only accepts the owner's exact PR69 installed source blobs (addon 40c7d033c75ebb7b5510f5bb270875e5e3ddb597, camera ea2930d7d49b3be44accadbe488c4616bb375f91, report 28eb31a987d0a725715d0fb8d08949a565977707), the protected original handoff/worker, existing untouched end-hook/policy/coordinator, and the idle/both protected print guards; unknown owner source edits refuse. It saves three original files to a private 0700 receipt directory, interactive `sudo systemctl restart klipper` with new service generation/runtime verification, and exact original-source rollback if installation is refused. No printer source is touched by GitHub work itself.

Owner-installed PR68 original final-only optical measurement has already succeeded physically, and PR69 compact pre/final report is owner-observed at 23:43. **The new multi-line tool-coordinate output has only offline synthetic camera evidence/transaction tests; it has not yet produced a physical report on the printer.**

Replace the placeholder revision below with the reviewed merge SHA after CI and merge:

```bash
mkdir -p /home/pi/AutoXY_Diagnostics
REV=MERGED_COMMIT_SHA
curl -fL --retry 3 "https://raw.githubusercontent.com/peteoak/ratos-vaoc-auto-xy/$REV/scripts/rc16_postprint_detailed_xy_upgrade.py" -o /home/pi/AutoXY_Diagnostics/rc16_postprint_detailed_xy_upgrade.py
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_detailed_xy_upgrade.py check
# Expected READY_FOR_DETAILED_NOZZLE_XY_UPGRADE
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_detailed_xy_upgrade.py install --ack-idle-maintenance-window
# Expected NEW_RUNTIME_VERIFIED; keep ACTUAL private receipt
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_detailed_xy_upgrade.py status
# Expected DETAILED_NOZZLE_XY_RUNTIME_VERIFIED
```

Rollback with the exact install-returned receipt, not an invented directory:

```bash
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_detailed_xy_upgrade.py rollback --ack-idle-maintenance-window --receipt /home/pi/AutoXY_Postprint_RC16_Backups/rc16-postprint-nozzle-detail-ACTUAL/receipt.json
```

Original protected printer offsets are not printed or modified. The owner controls physical camera travel clearance, and the one-use macro button supplies ACK=1 automatically. No second print is initiated by installer.
