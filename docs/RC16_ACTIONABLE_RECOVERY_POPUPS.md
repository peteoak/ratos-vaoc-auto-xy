# RC16 — actionable calibration-failure popup (motion-lab variant)

**Stage:** Source and offline tests only. Not installed on the owner's RatRig. The original version-pinned RC16 controller is untouched.

## Operator expectation

A calibration failure popup must show **which nozzle/capture failed, which validation rejected it, and what can safely be done**. The system must distinguish an observed failure from an inferred physical cause. In particular, the existing error `No plausible nozzle rim` is **not** proof of an obscured nozzle: the real rim can also be outside the fixed 96px reference acceptance region, as shown by owner December images.

The experimental motion-lab controller `src/auto_xy_gate_rc16_motion.py` now uses the diagnostic report and the two failed camera-attempt messages to describe:

- `NOZZLE_RIM_NOT_CONFIRMED` with the exact capture stage; explains **either filament/ooze obstruction or out-of-window position** and directs inspection rather than assuming cleaning will fix it.
- `NOZZLE_AMBIGUOUS`, `NOZZLE_RADIUS_MISMATCH` and `CAMERA_CAPTURE_FAILED`, with distinct actions.
- `CAMERA_SCALE_INCONSISTENT`, `POSITION_NOT_REPEATABLE`, `ALIGNMENT_NOT_VERIFIED`, `ALIGNMENT_NOT_CONVERGED`, and unknown fault; unknown never fabricates an action or camera cause.

Messages are bounded and sanitised to prevent a worker error, filename or malformed report from injecting `// action:prompt_...` controls. They are **display-only** and never used in print-mode selection, held-file guarding, retry eligibility, printer movement or automatic state transitions.

## One-use retry behaviour

For a genuinely recoverable no-write protected failure, the **already existing** `AUTOXY_PRINT_RETRY` command holds the original virtual-SD file paused, preserves active VAOC and heaters, and only re-runs automatic calibration **once after operator approval**, subject to unchanged homing, all steppers, tool, current pose, offsets, camera temperatures and the existing fault/retry one-use flags. Successful alignment must still pass all normal checks before the held original file may be continued. An unsuccessful second attempt routes to native manual VAOC where safe; otherwise cancel. The popup **never automatically retries when a user removes filament** because physical intervention could move the nozzle or invalidate its previously verified pose. Standalone/legacy failures continue using their separate `AUTO_XY_RETRY_ONCE` flow, and previously aborted legacy prints cannot be resumed.

The retry button is labelled `Recheck nozzle then retry AutoXY once`; it calls the **same** guarded command, not raw `RESUME` or `M24`. Where the no-write/pose/retry proof is missing, no retry button is shown.

**Safety notice:** A hot nozzle and heated print chamber are hazardous. Operator cleaning is optional and only possible where loose material is accessible without touching hot metal, moving the carriage, changing tools, heating targets, motor state or bed position. Otherwise use native manual VAOC if safely eligible or cancel. Do not show `NOZZLE_OBSCURED` as a definitive cause without a separately validated image classifier.

## Validation before release

- Offline synthetic tests cover plausible unseen rim, HTTP errors, ambiguous circles, missing radius, unknown error, hostile prompt-control payload, observed stage, both protected and legacy popup modes, and no change to recovery state or button authorisations.
- A future strictly pinned supervised installer must package the compatible controller, detector and worker source variants as a cohesive unit, with rollback and no live print. **No legacy pinned installer sources may be modified** to accept unreviewed changes.
- Printer-side Mainsail popup rendering and cold/warm nozzle-failure handling must be observed. Confirm that cleaning does not move the nozzle; successful guarded automatic retry restarts the held print only after fresh independent alignment, and incorrect/unstable state refuses without cancelling the fault latch.
