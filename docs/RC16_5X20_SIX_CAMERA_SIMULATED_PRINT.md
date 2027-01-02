# RC16: Five-cycle 200mm simulated IDEX print — six real VAOC checkpoints

**2 January 2027. Automated offline tests completed; owner printer run NOT performed.**

## Exact owner request

Simulate a print, WITHOUT extruding filament, for five complete cycles. Each cycle comprises 20 alternating T0↔T1 tool changes performing a 200×200mm centre-bed square of ±45° infill with 3mm *perpendicular spacing*. Maintain bed 60°C, both nozzle thermistor targets 125°C, both model cooling fans 40% and simulated-print Z=10mm. Take the **same optical T0/T1/T0 VAOC measurement** at time 0 and **after every one of the five groups of 20 toolchanges**, for **SIX full camera checkpoints**, preserving the original pre-test reference. Record original/current T0 X/Y, T1 X/Y, relative T1-T0 X/Y, change from original, T0/T1 temperatures, chamber air temperature and elapsed time. Both tools have independent X carriages **ON A SINGLE SHARED Y GANTRY**; common Y camera-frame movement is one common-mode observation, not two independent Y motor motions. No offset correction during the experiment.

### Technical architecture

A **standalone console G-code command**, `AUTOXY_STRESS_RUN ACK=1`, runs within the existing AutoXY Klipper extra (not as a virtual-SD file). It **synthesizes and executes the actual G0/G1 movement G-code** and invokes the existing native fixed camera VAOC engine at all six checkpoints. This avoids defeating the authenticated RC16 virtual-SD print-start / inline-postprint safety design, which deliberately prevents arbitrary camera motion inside an active protected file.

User runs **ONE command**, and AutoXY controls all 100 tool switches and 6 camera checkpoints. No unimplemented `AUTOXY_STRESS_MEASURE INDEX=` placeholders remain. The earlier raw `.gcode.txt` draft must **NOT** be uploaded; it contained unknown checkpoint commands and lacked RatOS protected-file metadata. This self-contained Klipper console engine generates the real movement and measurements on demand.

**The simulated motion is not a normal print:** there is no `START_PRINT`, `END_PRINT`, E/extrusion, slicer/postprocessor requirement, virtual SD file, Beacon probing or nozzle offset correction. Original protected real-print behavior remains unchanged. The command deliberately refuses to run if a real print is active/paused, an SD file is selected, a protected RC16 handoff is held, native VAOC is active, printer is unhomed, an AutoXY fault is present, or motors are disabled. It uses owner acknowledgment `ACK=1` and an idle-only phase throughout.

### Movement geometry

Nominal 300×300mm bed; X50–250, Y50–250. Preflight refuses other configured dimensions (rather than projecting this profile onto an unknown printer).

- T0: 95 lines at +45°; T1: 95 lines at −45°, each 3mm apart normal to the diagonal. Lines begin and end exactly on the square boundary (minimum nonzero segment).
- One 20-toolchange group: **21 alternating tool visits** (T0,T1,...,T0) and 190 diagonals, divided as 11 T0 visits and 10 T1 visits.
- Five groups: **100 toolchanges**, 950 diagonal toolpath segments, five separate 20-toolchange simulated layers at Z=10mm (same height throughout; no E).
- Each tool visit uses existing RatOS `_SELECT_TOOL T=0/1 TOOLSHIFT=false` in idle nonprinting mode; this parks inactive toolhead using native RatOS and **does not retract/extrude/purge** even though the nozzles are only at 125°C. Switching with `T0`/`T1` normal print mode could attempt cold extrusion and was intentionally avoided.
- Commands use `G90`, `G0 ... F9000`, `G1 ... F6000`, `G1 Z10 F1200`, and explicit `SET_FAN_SPEED FAN=part_fan_t0/part_fan_t1 SPEED=0.4`. Infill G-code is submitted in batches per tool visit, preserving firmware look-ahead across adjacent diagonals and performing M400 at natural toolchange boundaries, rather than forcing a full stop after every motion line.
- The **native** fixed VAOC macro handles safe Z travel before camera motion, may temporarily use camera-specific cooling fan speed during optical measurement, and restores its non-print state before the next simulated Z10 path. Both model fans are explicitly reset to 40% for every path visit.

### Camera protocol (all six checkpoints)

- If hotend preheat or chamber conditions are not comparable, the program waits for T0 and T1 **actual** thermistors to reach 125±existing `thermal_stability_band_c` (normally 2°C) and be mutually matched inside existing `camera_temp_pair_tolerance`. Bed must be 60±2°C and all targets must remain T0=T1=125°C, bed=60°C for at least `thermal_stable_seconds` (normally 5s).
- Initial checkpoint calls the existing native `_VAOC_START` in idle context with *already-homed XYZ*, the commissioning camera reference and original anti-backlash approach. Uses the original two-tool camera scale calibrations and independently verified T0/T1/T0 camera image pairs to establish the **initial T0 optical position as X=0,Y=0**. It does not call `_VAOC_SET_TOOL` or change saved offsets.
- Subsequent checkpoints call native VAOC again, use the SAME initial camera pixel-to-mm transform, measure T0/T1/T0 with **two fresh independently captured camera images at each of the three poses**, and compare both nozzle optical centres with the original T0/T1 reference. Every camera pose's actual T0/T1 and bed thermistor readings must still match the test's thermal targets.
- A relative out-of-tolerance alignment (e.g. −0.05516mm) **is recorded rather than automatically corrected or treated as a reason to discard all subsequent measurements**. Optical ambiguity, failed return/scatter check, excessive relative movement >0.300mm, temperature mismatch, unhoming, disabled steppers, VAOC fault, unexpected offset change, cancellation or other safety issue aborts and reports why.
- After each camera measurement, native `_VAOC_END` executes before next pattern (and restoring previous camera fan behavior). The test will attempt to exit native VAOC if a camera failure occurs, but a partial native VAOC failure may still require the operator's established guarded manual recovery.
- Same original T0 optical origin is held for all six checkpoints, not re-zeroed between cycles. Report includes per-tool optical movement from original, relative alignment (T1−T0), alignment change from original, matched nozzle and bed temperatures, chamber temperature source/value, and elapsed since initial camera checkpoint.
- The code preserves original saved nozzle offsets and original RatOS print macros. No `SAVE_VARIABLE` or `_VAOC_SET_TOOL` is called in the new experiment. Native VAOC temporarily clears/restores active named G-code offsets as it normally does.

### Installation

One source-pinned transaction `scripts/rc16_sixcheck_simulated_print_install.py` updates only `/home/pi/auto_xy/klipper/auto_xy_gate.py` after exact old source checks. It supports four known installed source layouts: (1) PR73 original, (2) PR73+PR71 recovery popup, (3) PR75 no-write experiment, (4) PR75+PR71 popup. It preserves original RatOS START_PRINT, END_PRINT/M84, protected handoff/worker, PR74 temperature-matched postprint addon, offsets and all printer configs. No new virtual SD hooks or macros.

It first verifies the printer is idle and source pins, creates a private original-source backup and receipt (0700 directory/0600 receipt), restarts Klipper using the established interactive `sudo systemctl restart klipper` transaction, verifies a new live service generation, and supports receipt-only source restoration and verified runtime rollback. It refuses unknown owner-local edits rather than overwriting them. Owner controls no-new-prints maintenance window; no exclusive lock is imposed.

From a **reviewed merged commit**:

```bash
mkdir -p /home/pi/AutoXY_Diagnostics
REV=061ac165e7f15c1049de577563e0eed1dc3fabc0
curl -fL --retry 3 "https://raw.githubusercontent.com/peteoak/ratos-vaoc-auto-xy/$REV/scripts/rc16_sixcheck_simulated_print_install.py" -o /home/pi/AutoXY_Diagnostics/rc16_sixcheck_simulated_print_install.py
python3 -B /home/pi/AutoXY_Diagnostics/rc16_sixcheck_simulated_print_install.py check
# expected READY_FOR_SIXCHECK_SIMULATED_TEST
python3 -B /home/pi/AutoXY_Diagnostics/rc16_sixcheck_simulated_print_install.py install --ack-idle-maintenance-window
# expect NEW_RUNTIME_VERIFIED and ACTUAL private receipt
python3 -B /home/pi/AutoXY_Diagnostics/rc16_sixcheck_simulated_print_install.py status
# expect SIMULATED_PRINT_SIXCHECK_RUNTIME_VERIFIED
```

**Physical experiment:** Clear the bed/camera swept area and ensure machine XYZ has been freshly homed normally, default RatOS tool T0, and independent IDEX single mode. Existing AutoXY fixed thermal strategy should be fixed targets T0/T1=125 (this test requires them and refuses otherwise). Run the following **from Mainsail console**, not by uploading a virtual SD G-code file:

```gcode
AUTOXY_STRESS_RUN ACK=1
```

The test establishes 60°C bed/125°C hotend targets and waits up to 1200 seconds for initial thermal conditions. After the final checkpoint, it restores the original bed/nozzle heater targets, switches model fans off and keeps the motors enabled for supervised inspection. Run normal motor-off separately once measurements are safe if desired.

**Diagnostic data:** private `/home/pi/auto_xy/print_gate_runs/YYYYMMDD-HHMMSS_simstress/simulation.json` with six camera checkpoints, five movement cycle records and saved offset equality; `checkpoint_0..5/report.json` plus original full-resolution JPEG images for each camera visit. Images remain local and subject to existing operator cleanup policy. No print is authorized by this experiment.

**Rollback:** `python3 -B /home/pi/AutoXY_Diagnostics/rc16_sixcheck_simulated_print_install.py rollback --ack-idle-maintenance-window --receipt /ACTUAL/private/receipt.json` using exact original installer receipt.

### Test coverage and limitations

Four source variants Python 3.9 parses; synthetic tests verify both ±45° 95-line 3mm hatch geometry bounded within 50–250, toolchange count, no E/print/M84/offset writes, real-photo reference and out-of-tolerance reporting, temperature mismatch refusal, and 5×20+six-checkpoint state machine/report. Installer tests verify four source hashes, private backup/rollback and no original offsets/config file modification. **No physical XYZ/camera/test performed remotely.** The user must supervise printer clearance and compare real camera evidence before trusting mechanical conclusions. A stable hotend thermistor is not proof the gantry and camera mounts are fully equilibrated; chamber variation and common shared Y must be considered.

## Published 2 January 2027 release and read-only results summary

Merged PR #76 at `8ca9091012a76f1f0a8fef34f076b10187ac8f66`. Later safety and verification improvement **d7e889cbf11780e432f861ca0f69e6b8831f5354** added per-tool-pass actual thermistor and bed-temperature checks, and **061ac165e7f15c1049de577563e0eed1dc3fabc0** pinned the exact final four source variants, one-file installer, and report analyzer in the development source manifest.

The installer itself embeds reviewed `REV=a47431ff930c4f99ca4cd99da523b09e3f4b9a9b` for the final four controller variants and checks their exact Git blobs before replacing anything. Its private rollback works for either an original PR73 gate or an installed PR75 no-write gate, including both enhanced recovery-popup variants. **GitHub source is not installed on the printer until the owner explicitly runs the installer and confirms its status**.

The thermal guard also monitors **actual T0 and T1 nozzle temperatures, targets, and bed actual/target temperatures before EVERY one of the 21 tool visits per cycle**. If either nozzle or bed drifts outside the existing accepted band, it stops the experiment rather than silently logging unmatched-camera conditions.

Download read-only analysis after the physical test (this does not communicate with Moonraker or send G-code):

```bash
REV=061ac165e7f15c1049de577563e0eed1dc3fabc0
curl -fL --retry 3 "https://raw.githubusercontent.com/peteoak/ratos-vaoc-auto-xy/$REV/scripts/rc16_stress_5x20_readonly_report.py" -o /home/pi/AutoXY_Diagnostics/rc16_stress_5x20_readonly_report.py
python3 -B /home/pi/AutoXY_Diagnostics/rc16_stress_5x20_readonly_report.py --latest
```

It validates six camera checkpoints, all five 20-toolchange groups, 95 T0/T1 hatch lines per cycle, consistent relative optical XY changes and the original-offset equality check. It prints each checkpoint's X/Y and actual nozzle/chamber temperature, and records that Y movement is **one shared gantry**, not independent T0/T1 Y axes. It reports partial or failed runs honestly. Private source images remain on the printer.

**Current test status:** offline source/test runner and installer rollback tests passed; no physical movement or first camera run of the new program was performed remotely. Owner verification is outstanding.
