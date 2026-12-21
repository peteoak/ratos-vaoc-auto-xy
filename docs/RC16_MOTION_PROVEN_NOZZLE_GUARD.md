# RC16 — motion-proven provisional nozzle guard (experimental, default OFF)

**Date:** 21 December 2026. **Stage:** Offline candidate. The currently installed printer calibration software has not been changed. No unattended-print approval.

## Why the stationary 96px guard cannot apply to every sweep pose

The installed `two_stage_roi` detector accepts a normal-light Hough candidate only within 96px of the commissioned `registration_center_px`. The source also commands ±0.2mm camera-scale sweeps at approximately 280–310px/mm, moving the actual rim about 55–65px for each 0.2mm step. A nozzle that begins away from its commissioned reference can therefore leave the fixed 96px circle at a commanded sweep extreme, even with a unique correctly detected rim.

The owner privately supplied ten December run reports and images. **No original raw pictures or private printer profile are stored in GitHub.** Three visible-rim failures showed independent geometric candidates close to a *motion-predicted* position; two other failures showed substantial physical filament obstruction. A naive relaxation of the commissioned centre boundary could incorrectly accept a bright filament deposit.

## Design: use existing camera frames, not mandatory extra anti-backlash snapshots

The **original** `approach()` path performs four safe backlash/settling moves, but **captures no images during those moves**. Every normal axis calibration already takes three fresh images at `-0.2,0,+0.2` after settling; the T0 preflight and T1 X-zero images provide independent early anchors. No new printer motion or heating is needed.

An opt-in guarded path (`motion_verified_guard: True`, default **False**) is implemented only in independent **motion-lab** source variants:
- `src/auto_xy_gate_rc16_motion.py`
- `src/auto_xy_detector_rc16_motion.py`
- `src/auto_xy_vision_worker_rc16_motion.py`

**Immutable main-line RC16 source and historical installer pinned hashes are unchanged.** The motion variant must not be deployed by copying or renaming one file: the three files form a matched, separate experiment requiring its own future compatibility-checked installer and rollback. It recognizes only these two narrowly specified prediction circumstances:

1. **Third sample of the same axis:** after successful, commissioned-guarded `-0.2` and `0.0` captures, require an observed 0.2mm displacement magnitude of 26–140px (matching the existing calibrated range of 130–700px/mm). Predict the third centre by `P(+0.2) = 2*P(0) - P(-0.2)`. A stationary reflected ring cannot produce the requisite observed displacement.
2. **T1 first Y sample:** only after **fully accepted T0 X/Y calibration** and an independently commissioned-guarded, fresh **T1 X-zero** capture. Predict `P_T1(Y=-0.2)=P_T1(X=0) - 0.2 * slope_T0(Y)`. T0/T1 camera-scale agreement remains independently tested in the existing full calibration, so this prior is provisional and must not replace the T1 fit.

When predicted centre is still well inside the original commissioned 96px window (<=84px from the commissioned reference), **use the existing detector unchanged**. When close to or beyond its boundary, the provisional path is allowed **only** if all of the following hold:

- Opt-in configuration, commissioned `two_stage_roi`, valid fresh same-run inputs, verified tool and motion pose, and bounded physical displacement relative to the commissioned reference.
- The worker keeps the original commissioned nozzle **radius ±18px**, unique Hough candidate and independent annular corroboration. The predicted centre is a temporary *capture* location; it **does not become a new commissioned calibration point**.
- Use **12px maximum from the predicted location**, not another 96px search radius. Do not move the global 96px gate or expand the general tolerance.
- Require two separately fetched camera images at the identical pose. Each must individually pass detector and photo/geometry rules; the accepted centres must agree within **8px** and the independently detected rim radii within **8px**. If the second frame fails or the pair is inconsistent, the protected print remains blocked.
- All existing three-point scale fitting, XY precision/return checks, T0/T1 scale-difference limits, second-tool settlement, bounded offset correction, two independent in-tolerance confirmations and fail-closed recovery guards still apply. **No captured image alone authorizes a print or writes saved offsets.**
- No use of previous-print XY calibration or prior camera tracking to bypass the motor-off rehome and new live measurement requirements.

### Private offline replay evidence

The same-run movement model was evaluated against images from the owner ZIP (which remains private). These are **independent Hough predictions and frame results**, not proof of an installed patch:

| Failed scene class | Predicted-to-Hough distance, first and second JPEG | Expected preliminary result |
| --- | --- | --- |
| Visible T1 Y first extreme, T0-Y-vector prior | about 3.7 / 7.3px | Both near 12px motion prediction, centre/radius pair stable |
| Visible T0 Y last extreme, first run | about 3.8 / 2.8px | Both near 12px motion prediction, centre/radius pair stable |
| Visible T0 Y last extreme, second run | about 8.8 / 9.7px | Both near 12px motion prediction, centre/radius pair stable |
| Filament-obstructed T0 X last extreme | about 29px / 13.5px | **Fail closed**; neither both match predicted 12px criterion nor consistent radius |
| Filament-obstructed T0 preflight | no motion proof | Keep original commissioned hard refusal |

There is **no guarantee** that an object moving with the nozzle is the nozzle rim: a reflection or attached filament can also move. The full scene remains subject to individual Hough, radius, independent annular and, where ambiguous, original commissioned-photo evidence. A two-image consistency check mitigates transient blob selection but does not magically prove physical nozzle identity. Do not treat these checks as a replacement for physical verification.

## Offline test and release contract

- New unit tests exercise the original 96px behaviour when flag is OFF, same-axis prediction, T0-to-T1 first-Y proof, stationary or implausible motion refusal, 12px provisional bound, two-frame agreement, unstable blob refusal, radius and multiple-circle refusal.
- **No saved printer offsets, printer.cfg or Klipper configuration are changed by GitHub changes.** Historical version-pinned updater sources and installer contracts remain untouched. A reviewed exact-source idle-only installer/updater and supervised real printer verification are required before enabling this feature.
- Rehearse fresh initial T0 preflight failure, obstructed T0 X sweep, visible T0/T1 Y extremes, camera HTTP errors and interrupted second capture; confirm old successful runs still pass and all offset/guard interlocks remain intact.
- If live failures reveal that the T0 Y scale is not a safe prior for T1, abandon or tighten this one provisional step. Never silently widen commissioned limits in production.
