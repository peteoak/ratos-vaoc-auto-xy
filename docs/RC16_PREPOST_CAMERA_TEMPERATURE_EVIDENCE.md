# AutoXY RC16 — actual nozzle temperatures at pre/post optical camera poses

## Motivation and observed scope (2 January 2027)

The operator asked whether pre-print and post-print AutoXY observations use the same nozzle temperatures. Current source does **not guarantee matching temperatures**: pre-print can use RatOS or slicer-derived camera preheat; post-print `_cool_before_camera` sends `TURN_OFF_HEATERS` and waits until existing camera temperature cap is satisfied. Camera cap compliance **does not imply equal readings**. No historical console log can prove pre/post temperatures because the previous release did not record temperatures alongside the final accepted camera poses.

Goal: observe true physical thermistor readings at the same moments as accepted preprint and postprint T0/T1/T0 optical measurements **without changing heaters, timing, motion, saved offsets, correction, original RatOS END_PRINT or opt-in flow**.

## Source implementation

- Two source-pinned variations of the RC16 gate are supplied, differing ONLY by whether the previously released PR71 recovery popup is installed. `src/auto_xy_gate_rc16_temperature_evidence.py` is the original RC16 baseline with read-only camera-pose temperature sampling. `src/auto_xy_gate_rc16_recovery_temperature_evidence.py` preserves PR71's detailed recovery popup and adds the same telemetry. The old release source files remain untouched.
- At EACH existing `gate.measure(matrix,label)` T0-start, T1 and T0-return capture, immediately after accepting the optical frame pair, read T0 and T1 actual thermistor temperatures and requested targets through the existing `nozzle_states()`, plus heater-bed actual/target, with a read-only snapshot. Save in that measurement's existing `report.json` record as `camera_pose_temperature_samples_c`; exact names/axis/tool of optical measurement retained. Missing/non-finite telemetry is explicitly NULL and **cannot convert a valid nozzle alignment into a failure**.
- The already-signed postprint camera helper and classifier carry those snapshots from each of the TWO existing final-only optical runs. No extra image captures or moves. The postprint report enrichment matches the original preprint report's `final_error_mm` to the exact final accepted image-measurement label and takes actual T0/T1 sensor values at its `t1` photo position; it compares against the average actual at the `t1` position in the two postprint optical runs.
- The console now appends a separate line: `Nozzle sensor temperatures AT camera: BEFORE T0 ... T1 ...; AFTER T0 ... T1 ...; change T0 ... T1 ... . Postprint heaters OFF; thermal readings are evidence, not proof of movement cause.` Machine nozzle temperatures are the printer's hotend thermistor readings, **not direct expansion/metal tip temperatures**. Differences are observational; they cannot establish thermal drift without a controlled same-temperature experiment and reliable homing epoch.
- The structured report includes preprint actuals/targets, postprint actuals/targets and difference, spread between the two postprint captures, `sampling=SENSOR_AT_T1_CAMERA_POSE` and flag `matched_temperature_confirmed` only when BOTH actual sensor deltas are ≤2°C. This flag means sensor readings match within a declared diagnostic band, **not** that camera/gantry/mechanical positions are qualified. Missing historical or unavailable sensor data preserves previous successful XY message and result, with no fabricated temperatures.
- Shared Y gantry on RatRig V-Core 4 IDEX: common Y camera-relative shift of both nozzles should not be described as two independent mechanical Y gantry displacements. Relative T1-T0 X/Y remain alignment metric.

## Owner printer deployment status

Owner physically confirmed working PR70 detailed pre/post camera positions and relative offset; PR71 recovery popup installation on printer is unconfirmed. Do not presume GitHub changes installed. One source-pinned transactional installer supports **EITHER exact verified old RC16 gate or PR71 popup gate**, refuses every unrecognised/owner-modified gate. It changes four files only (gate, optional final-only addon, optional camera helper, optional final reporter) with private 0700 backup and original receipt, guarded idle check and owner-acknowledged maintenance window, interactive sudo Klipper restart and exact source rollback. No changes to G-code generator, original print handoff, camera config, heater/macros, saved offsets, existing RatOS print/park/motor shutdown, or offset corrections. All temperature tests are **offline simulated** until owner first installs and captures a real new pre/post temperature report.

Download from immutable reviewed **merge SHA** once source test suite passes; commands:

```bash
mkdir -p /home/pi/AutoXY_Diagnostics
REV=MERGE_COMMIT_SHA
curl -fL --retry 3 "https://raw.githubusercontent.com/peteoak/ratos-vaoc-auto-xy/$REV/scripts/rc16_prepost_camera_temperature_upgrade.py" -o /home/pi/AutoXY_Diagnostics/rc16_prepost_camera_temperature_upgrade.py
python3 -B /home/pi/AutoXY_Diagnostics/rc16_prepost_camera_temperature_upgrade.py check
# READY_FOR_CAMERA_TEMPERATURE_EVIDENCE_UPGRADE
python3 -B /home/pi/AutoXY_Diagnostics/rc16_prepost_camera_temperature_upgrade.py install --ack-idle-maintenance-window
# NEW_RUNTIME_VERIFIED, private receipt
python3 -B /home/pi/AutoXY_Diagnostics/rc16_prepost_camera_temperature_upgrade.py status
# CAMERA_TEMPERATURE_EVIDENCE_RUNTIME_VERIFIED
```

Use **actual receipt returned by install** with `rollback --ack-idle-maintenance-window --receipt /exact/receipt.json` to reverse; never construct an assumed directory. No data persisted externally and private camera images/reports must not be committed to GitHub.

The pre/post match diagnostic is purely observational. Do not alter preprint heater target to match postprint cool state or delay/heat postprint based on this diagnostic; evaluate real sensor data first.
