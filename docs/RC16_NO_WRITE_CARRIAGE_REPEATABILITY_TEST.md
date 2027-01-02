# AutoXY RC16 — supervised no-offset-write IDEX carriage repeatability test

**2 January 2027. Source-tested only; physical printer test not claimed.**

## Problem to isolate

Owner's actual 19:17 pre/post thermal-matched T1-vs-T0 XY changed X=-0.02915 mm, Y=-0.00734 mm while final T1-vs-T0 X=-0.05516 mm was outside the ±0.030 mm printing acceptance window. Actual T0/T1 camera sensor readings were matched (pre T0 125.5/T1 125.0°C; post T0 125.0/T1 125.1°C) and chamber air changed 25.8→26.8°C across 4m56s. The RatRig V-Core 4 IDEX has **two INDEPENDENT X CARRIAGES on one COMMON Y GANTRY**. Do not interpret common Y camera-relative motion as two independent gantry errors.

This is a **controlled camera/kinematic repeatability test**, not a full proof of carriage expansion or thermally isolated long-print drift. Run only with no model, an empty/clear print area and camera clearance confirmed by operator. It performs normal native VAOC tool selection and the existing Original anti-backlash approach. It DOES move both tools; does NOT print/extrude, run a new G28, correct saved nozzle XY/Z offsets, or edit printer.cfg.

## New Mainsail command

```gcode
AUTO_XY_REPEATABILITY_TEST TOOL_CHANGES=20 ACK=1
```

Only in idle state with no selected/active virtual-SD print, no fault or active VAOC, XYZ already homed, commissioned camera, original settling path, AutoXY ON, and both nozzle thermistors actually **within the existing configured camera band** of their current 125°C (or existing configured) targets and within each other's existing pairing tolerance. Operator must control preheat and homing separately. The command does not heat, home or adjust the temperature targets. It requires `ACK=1` and an even tool-change count from 2 to 40. Default 20.

The implementation is built directly on the already implemented `AUTO_XY_ENDURANCE_RUN` physical movement/camera capture path, but with a locally held **forced observation-only** flag. It uses the existing full camera scale/check, two independent initial nozzle XY checks, and then repeated alternating T0/T1 visits. In this mode, the offset-write correction loop is NEVER entered; all original saved nozzle offsets are checked throughout the visits. The existing native VAOC entry/exit, motor/homing/camera temperature and print-start guards remain. No new special motion is invented. The original `AUTO_XY_ENDURANCE_RUN` command is unmodified when invoked independently; it can still perform calibration corrections, so use **only the new** `AUTO_XY_REPEATABILITY_TEST` command for no-write experiments.

The existing endurance photo protocol captures **two independently accepted images (A/B) on each visit**. For `TOOL_CHANGES=20`, there are 21 visits, 42 endurance images plus the separate camera scale and initial verification images. Every visit stores:
- Individual X/Y camera-centre change for that tool relative to its first visit, in millimetres.
- `B-A` within-visit optical variation, T1-relative-to-the-preceding-T0 pair change.
- BOTH T0 and T1 actual and requested sensor temperatures, and chamber air temperature where configured.
- Exact report offset snapshot, monotonic capture evidence and source JPEG hashes.

The original path performs X/Y 0.25 mm anti-backlash settling before every capture. Thus a repeatability experiment qualifies **the established camera/approach/toolchange method**, not an untouched raw carriage arrival. The camera is a fixed reference: movements can also include image-registration and mount changes. Since both tools share Y, prioritise **X independent carriage dispersion** and **relative T1-to-T0 X**. Common Y may be a single shared gantry/camera reference shift.

## Safety and error recovery

No input to this test can grant a print permission or reuse calibration for a future job. If camera repeatability, homing, optical detection, motor or temperature guard fails, the existing fail-closed gate stops. The full calibration engine may latch an AutoXY fault and leave the original VAOC physically active on an interrupted test; follow native VAOC/manual guarded recovery rather than issuing raw RESUME/M24 or force-clearing flags. The original saved offsets are not automatically adjusted by this test. Runtime-level AutoXY retry/fault status variables are still maintained by the established gate (these are NOT nozzle-offset writes). On a successful test it exits native VAOC normally; future prints must freshly home/heatsoak/measure after motor disable.

For meaningful physical comparison, do not heat/cool different nozzles differently, don't allow chamber temperature to vary substantially without noting it, and don't assume the camera frame itself is stable. The new report should be examined alongside optical quality and pre/post thermal evidence. First test with 20 changes; if stable, a later 40-change test may reveal duration-dependent effects.

## Source-safe install

The one-file private transactional installer is `scripts/rc16_no_write_repeatability_install.py`. It accepts **ONLY** the two exact known PR73 chamber-temperature controller variants (with or without already installed PR71 detailed recovery popup) plus the reviewed PR74 matched-nozzle-temperature addon and untouched protected print infrastructure. It refuses other owner-edited/partial printer source versions rather than overwriting them. Preserves the original RatOS `END_PRINT`, protected file coordinator, postprint optical addon, camera camera-worker, printer config and all stored nozzle offsets. It saves a private original controller backup and receipt, performs an owner-supervised interactive sudo Klipper restart, verifies new service generation and guarded runtime, and supports exact backup receipt rollback. Do not claim installed until owner verifies.

Download from immutable merged commit once reviewed. With printer idle:

```bash
mkdir -p /home/pi/AutoXY_Diagnostics
REV=75a0a554247855c52ce0672f1d72a68396610840
curl -fL --retry 3 "https://raw.githubusercontent.com/peteoak/ratos-vaoc-auto-xy/$REV/scripts/rc16_no_write_repeatability_install.py" -o /home/pi/AutoXY_Diagnostics/rc16_no_write_repeatability_install.py
python3 -B /home/pi/AutoXY_Diagnostics/rc16_no_write_repeatability_install.py check
# READY_FOR_NO_WRITE_REPEATABILITY_INSTALL
python3 -B /home/pi/AutoXY_Diagnostics/rc16_no_write_repeatability_install.py install --ack-idle-maintenance-window
# NEW_RUNTIME_VERIFIED
python3 -B /home/pi/AutoXY_Diagnostics/rc16_no_write_repeatability_install.py status
# NO_WRITE_REPEATABILITY_RUNTIME_VERIFIED
```

The operator should separately **home the printer as ordinarily required** and set both existing camera targets in Mainsail (usually 125°C), then use the new command. It will refuse if not sufficiently stable, rather than auto-home or auto-heat.

The test writes its data to a new local private `/home/pi/auto_xy/print_gate_runs/YYYYMMDD-HHMMSS_idle/report.json`, `endurance_images.csv`, and when completed SVG charts in the same directory, using the existing retained storage policy. To summarise locally without changing anything, download `scripts/rc16_analyze_no_write_repeatability.py` and run:

```bash
python3 -B /home/pi/AutoXY_Diagnostics/rc16_analyze_no_write_repeatability.py --latest
```

The analysis prints T0/T1 camera-relative XY ranges, change in their relative XY, common/shared Y interpretation, per-tool thermistor range, chamber range and flags any incomplete/failed or temperature-drifting run. It verifies the original, pre-endurance and post-endurance offset evidence and refuses mismatched offsets. It sends **NO G-code**. Private images and all proprietary XY saved offset values stay on the printer, not in GitHub.

To roll back the new source use the ACTUAL receipt path returned during installation:

```bash
python3 -B /home/pi/AutoXY_Diagnostics/rc16_no_write_repeatability_install.py rollback --ack-idle-maintenance-window --receipt /actual/private/receipt.json
```

## Offline verification versus physical verification

Offline Python mocks test proper ACK and no-write flag lifetime, temperate matching, idle/homing/VAOC fault refusal, exact controller source hashes/backup/rollback, report schema, original offset equality, and shared Y interpretation. They do not physically prove nozzle-capture motion or print quality. The current installed gate source still needs exact-match checking via the `check` command. A GitHub merge alone does NOT mean new code is installed.

## Published source verification

Merged [PR #75](https://github.com/peteoak/ratos-vaoc-auto-xy/pull/75) at `a3f28cb4c2369d957d15cf74222d4b9797e08e7f`; final installer revision-pin correction committed at `b683fb68dcdbfb66b7277906ac67886f2284761b`; source manifest refreshed at `75a0a554247855c52ce0672f1d72a68396610840`. Pinned download SHA includes original/recovery controller variants, private installer and read-only analyzer. Main GitHub AutoXY RC15 dev5 offline test suite on PR head passed 1279 tests with 5 skipped, no failures (run 53267168793). Separate experimental rc16-development workflow still fails before reporting jobs and is not counted as a passed gate. The physical no-write repeatability run is pending operator execution; no offset-print calibration conclusion without real JPEG evidence and stable temperatures.
