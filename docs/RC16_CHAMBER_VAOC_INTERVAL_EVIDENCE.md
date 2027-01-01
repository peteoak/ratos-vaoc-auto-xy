# AutoXY RC16 — Chamber air temperatures and time between VAOC measurements

Date: 2 January 2027. Opt-in **diagnostic reporting only**. Does not heat/cool or change existing VAOC movement, original RatOS print completion, saved offsets, XY correction, camera frame count, or stepper behaviour.

## What the operator requested

Record the chamber air temperature during the verified pre-print VAOC and post-print VAOC, and show the elapsed time between them, alongside existing T0/T1 hotend temperatures and detailed optical positions. The V-Core 4 IDEX has **two independent X carriages on one common Y gantry**, so shared Y position relative to the fixed camera must not be misreported as two independent Y-axis drift events. Temperature and time must be controlled before making mechanical or thermal-drift conclusions.

## Reliable measurement definitions

- **Pre-VAOC camera temperature**: actual chamber air sensor reading when the last *successfully verified* pre-print T1 camera pose was sampled. The source record is the same original print's accepted optical measurement matching `final_error_mm`.
- **Post-VAOC chamber air temperature**: mean of chamber readings taken at the T1 camera poses during the two already accepted independent postprint T0/T1/T0 optical cycles. Both readings must come from the **same named** chamber sensor as preprint. If not configured or changed, report **unavailable**, not zero or a substituted heater element.
- **Elapsed time between VAOC**: `time.monotonic()` from last verified preprint T1 image to the **first** postprint T1 image of the same protected print. This includes the print and native end-of-print heater cooldown, but not any time after the first postprint T1 photo. `postprint_two_camera_readings_spread_s` records time between the two postprint T1 images. If monotonic ordering is invalid, omit the elapsed number, rather than using wall clocks or stale records. This is a *camera-sampling-to-camera-sampling interval*, **not** model-duration-only timing.
- **Sensor source**: preference order is exact Klipper objects `temperature_sensor chamber` (RatOS 2.1 standard), `temperature_sensor chamber_temperature`, `temperature_sensor chamber_temp`. A `heater_generic chamber_heater` is not automatically equivalent to chamber air; never infer room/chamber temperature from its element. The source and actual temperature are retained in each measurement; missing sensor/invalid data are recorded as explicit `null`.
- **Telemetry samples**: captured read-only at each existing T0-start, T1, T0-return pose, including actual hotend T0/T1 temperatures, targets, bed temperature, chamber sensor and monotonic stamp. They do **not** add extra camera images or printer movements.
- **Print release**: unaffected by missing sensor/status. Any optical failure remains under original fail-closed controls; successful optical proof is never downgraded by telemetry absence. No attempt is made to stabilize or match the pre/post nozzle or chamber temperatures in this release.

## Added console lines (illustrative values, not actual hardware evidence)

```text
Time between VAOC camera measurements: 2h 1m 15s (final preprint T1 image to first postprint T1 image).
Chamber air temperature (temperature_sensor chamber): BEFORE 42.0 C; AFTER 47.0 C; change +5.0 C. Recorded, not temperature-stabilised.
```

The existing lines for T0/T1 individual optical positions, common Y displacement versus fixed camera, relative T1-T0 alignment and both nozzle temperatures remain unchanged. No historical print can be assigned new chamber data retroactively. The prior genuine 09:29 physical printer reading had T0 124.7→97.2°C and T1 125.2→127.9°C, but **no chamber temperature** or authenticated VAOC interval; do not infer mechanical drift from that print.

## Installation

One-source-pinned transactional upgrade changes only TWO existing optional Klipper modules:

1. `klipper/auto_xy_gate.py` from exact PR72 controller source: original OR previously detailed PR71-recovery variant, preserving whichever popup was previously installed.
2. `klipper/auto_xy_postprint_rc16.py` from exact PR72 source to time/chamber reporting version.

It checks exact unchanged camera/report/end-hook/policy/coordinator/protected handoff/worker Git blob SHA, original unused RC15/RC16 source hashes, idle printer, source ownership and no selected/active virtual-SD file, then captures private 0700 directory/0600 receipt, uses interactive `sudo systemctl restart klipper`, verifies new service generation and original protected runtime. On failure it restores exact old source. Original RatOS `END_PRINT`, `printer.cfg`, saved offsets, postprocessor G-code and other printer changes are NOT touched. The owner retains responsibility for a printer-idle maintenance window.

```bash
mkdir -p /home/pi/AutoXY_Diagnostics
REV=MERGED_SHA
curl -fL --retry 3 "https://raw.githubusercontent.com/peteoak/ratos-vaoc-auto-xy/$REV/scripts/rc16_chamber_vaoc_interval_upgrade.py" -o /home/pi/AutoXY_Diagnostics/rc16_chamber_vaoc_interval_upgrade.py
python3 -B /home/pi/AutoXY_Diagnostics/rc16_chamber_vaoc_interval_upgrade.py check
# Expected READY_FOR_CHAMBER_VAOC_INTERVAL_UPGRADE
python3 -B /home/pi/AutoXY_Diagnostics/rc16_chamber_vaoc_interval_upgrade.py install --ack-idle-maintenance-window
# Expected NEW_RUNTIME_VERIFIED
python3 -B /home/pi/AutoXY_Diagnostics/rc16_chamber_vaoc_interval_upgrade.py status
# Expected CHAMBER_VAOC_INTERVAL_RUNTIME_VERIFIED
```

For rollback, use the **actual receipt path printed by the installer**:

```bash
python3 -B /home/pi/AutoXY_Diagnostics/rc16_chamber_vaoc_interval_upgrade.py rollback \
  --ack-idle-maintenance-window \
  --receipt /ACTUAL/PRIVATE/receipt.json
```

This has only been automatically tested with synthetic Klipper objects and simulated source installation. **Do not claim real printer installed or chamber readings verified** until owner confirms. The previous PR72 nozzle temperature report was physically verified; this new chamber/time enrichment is not.
