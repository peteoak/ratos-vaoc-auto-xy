# RC16: thermally matched post-print AutoXY measurement

**2 January 2027. Physical deployment is NOT yet verified.**

## User requirement and reason

Owner's genuine postprint T0 sensor measured 124.7°C at the final preprint camera and 97.2°C at postprint; T1 measured 125.2°C before and 127.9°C after. Those temperature differences make a mechanical-drift conclusion premature. The V-Core 4 IDEX has **two independent X carriages on one shared Y gantry**, so shared Y camera-frame displacement is a common-mode observation. Temperature must be stabilised first. Owner correctly points out AutoXY *already* has the nozzle camera thermal variables; do **not** invent another settings panel or temperature threshold.

- Existing fixed camera targets are `auto_xy_v2_thermal_fixed_t0/t1` (defaults 125°C each).
- Existing `thermal_stability_band_c` (default ±2°C), `thermal_stable_seconds` (default 5s), `thermal_wait_seconds` (default 300s), `camera_temp_pair_tolerance` (default 2°C), and max camera target/nozzle limits (default 150°C / 155°C).
- Preprint thermal mode can be RATOS, SLICER_DERIVED, or FIXED. FIXED must reuse the existing configured fixed targets; the final *actual* preprint verified T0/T1 sensor values must lie within the configured band. RATOS/SLICER_DERIVED use each nozzle's *actual verified preprint* temperature as their one-print postprint target to avoid inventing a new fixed calibration setting.
- The operator controls safe postprint camera travel; protected print, cancellation, homing and enabled stepper guards remain unchanged.

## Exact end-of-print sequence

1. The operator arms the next eligible independent two-tool print using the existing `AUTO_XY_POSTPRINT_NEXT_ON` button (which already internally supplies ACK=1).
2. The original protected START_PRINT completes physical homing, heatsoak and verified preprint T0/T1 optical measurement. Each existing T0-start/T1/T0-return image pair has actual hotend temperatures stored in `report['measurements'][i]['camera_pose_temperature_samples_c']`.
3. At the authenticated generated-file terminal, original RatOS native `END_PRINT` runs its established nonprinting user-park hook **before M84**. No change to RatOS macros or generated file is introduced.
4. Select only the final accepted preprint camera measurement matching `final_error_mm`, not a stale earlier cycle. Extract both real thermistors from its T1 photo. Require ALL THREE original T0/T1/T0 camera poses to have thermistor values within the original gate thermal stability band relative to the T1 baseline. Refuse measurement rather than inventing a comparable temperature if data are missing or original readings drifted.
5. Require original two actual nozzles to be within existing `camera_temp_pair_tolerance`; reject targets above original camera maxima. FIXED mode checks original measured values against existing configured fixed targets.
6. Issue only ephemeral `M104 T0 S...` / `M104 T1 S...` for the camera measurement. No bed/chamber heater writes and no persisted `SAVE_VARIABLE`. From a 200°C+ print, a cooldown is allowed **without any camera images or motion** until both nozzles are within real camera limits.
7. Wait using existing gate `thermal_stability_band_c`, `thermal_stable_seconds`, and `thermal_wait_seconds`; cap to existing `max_end_seconds` budget minus 90s for original optical observation/cleanup. Monitor authenticated print/cancel, motors, home and original saved offsets throughout. Abort if any unexpected M104 heater target change, timeout or lost sensor reading; no unattended print restart.
8. Only when stable and matching actual preprint sensor values, execute the original two independent final-only T0/T1/T0 optical cycles. Each of the SIX existing camera poses is post-checked for actual T0/T1 sensor matching within the same band; missing/excessive variation causes `NOT_RUN`, not a misleading successful pre-post drift classification.
9. Existing final-only XY, individual T0/T1 optical locations, shared Y/common-mode observations, chamber before/after temperature, elapsed from final preprint T1 camera pose to first postprint T1 pose and final XY tolerance report remain. New structured `thermal_comparison_qualified=true` and six postprint samples are provided only with independently valid optical and temperature evidence. This is thermistor comparison, **not** proof the whole carriage/gantry/camera has attained thermal equilibrium or proven cause of drift.
10. On any success or failure, if the hook modified heater targets, it issues `TURN_OFF_HEATERS` in `finally`; the original RatOS END_PRINT then continues for native park, motor shutdown and other cleanup. No SAVE_CONFIG, nozzle offsets, automatic homing, new print or authorization granted.

### Console indication (illustrative, not an actual measured printer run)

```text
AutoXY postprint nozzle temperatures matched and stable: T0 125.0/124.7 C; T1 125.0/125.2 C for 5s; camera tolerance +/-2.0 C.
AutoXY postprint FINAL_ALIGNMENT_IN_TOLERANCE
...
Nozzle sensor temperatures AT camera: BEFORE T0 124.7 C T1 125.2 C; AFTER T0 125.0 C T1 125.0 C; change T0 +0.3 C T1 -0.2 C. Postprint heaters matched during camera; thermal readings are evidence, not proof of movement cause.
...
Normal RatOS END_PRINT follows.
```

If the nozzles cannot reach stable matched temperatures **inside the existing safe 300-second end-hook budget**, the camera measurement is skipped and its exact cause is reported. The original print completion is not blocked. Never weaken the camera cap or change tolerance to force a successful optical result.

## Source-pinned supervised upgrade (one call even if PR73 was not installed)

Script: `scripts/rc16_postprint_matched_temperature_upgrade.py`.

- If the exact PR73 controller (either original or prior PR71 recovery-popup variant) and postprint addon are installed: one-file addon replacement, private original backup and rollback.
- If the exact PR72 nozzle-temperature controller and corresponding PR72 addon are installed: exact PR73 chamber/elapsed controller source plus new matched-temperature addon in ONE transactional installer; preserves whether PR71 recovery popup variant existed.
- All unknown, locally customised, or partial source states are rejected. Exact protected signed-file handoff/worker, original camera reporter and original RatOS END_PRINT are not altered.
- Private backups `0700` and receipt `0600`, interactive sudo Klipper restart (owner-controlled maintenance window, no exclusive lock), new service generation and loaded guard status. Receipt-based rollback reconstructs the ORIGINAL TWO-file PR72 plan even after the new controller would normally be detected as PR73.
- Only offline automatic Python and source/mock transaction tests performed. **Actual physical postprint matched-temperature verification has not yet occurred.** PR72 nozzle-temperature readings and PR70 detailed XY report were physically observed by owner.

Retrieve script from reviewed merge commit below once merged. Run `check`, `install --ack-idle-maintenance-window`, `status`. Expect `READY_FOR_MATCHED_POSTPRINT_TEMPERATURES`, `NEW_RUNTIME_VERIFIED`, and `POSTPRINT_MATCHED_TEMPERATURES_RUNTIME_VERIFIED`. Use exact returned receipt path with `rollback --ack-idle-maintenance-window --receipt /actual/receipt.json`.

No printer state is modified by GitHub publication; do not infer physical installation from a repository merge.
