# RC16: initial nozzle reacquisition after homing or thermal shift

**21 December 2026 — experimental analysis-only proof, NOT a printer feature.**

## The gap in RC16 and motion PR #29

Both original RC16 and the separate PR #29 motion-lab experiment start with `preflight_t0` which must be inside a fixed **96-pixel** circular commissioned-centre guard. The first negative axis sample must also pass that original guard before a same-axis motion prediction becomes possible. PR #29's two-frame confirmation and 12px predicted-location check can rescue certain **later sweep extremes**, but **cannot bootstrap a nozzle that has already moved >96px** from the commissioned reference after a big thermal change, homing repeatability error, camera relocation or mechanical change.

At the observed camera scale (~280–310px/mm) 96px corresponds to roughly **0.31–0.34mm** of image-plane displacement. This is not a certified mechanical homing accuracy tolerance. A larger drift could indicate thermal growth, an actual bad endstop, carriage settling, changed camera mounting, or nozzle obstruction: don't silently treat any of them as a harmless new camera zero.

## Safer two-stage design

**Stage A — normal path:** Keep commissioned 96px initial preflight and original camera shape/annular checks. PR #29's narrower motion-verified exception applies only after trusted measurements.

**Stage B — conditional reacquisition:** If initial nozzle detection specifically fails because position is out of the 96px area (but the image is valid), do not select a guessed circle or update commissioned data. An experiment can capture *candidate lists* at four poses **within the exact existing safe original anti-backlash motion envelope**:

- (0,0) at the start: `zero_before`.
- (−0.25,0): `x_negative`.
- (0,−0.25): `y_negative`; the carriage returns X to zero first, just as it does in current `approach()`.
- (0,0) after both moves: `zero_return`.

Motion receipts must prove actual verified carriage positions, current tool and enabled homing, not just queued G-code strings. The first image can contain several *untrusted* nozzle-sized candidates; candidates are not accepted as calibrated nozzle positions. Only accept a **unique 4-frame correspondence**, with each candidate independently Hough and annular qualified and inside the known rim radius; X and Y measured displacements physically plausible at `0.25*130..700px/mm`, non-collinear vectors, consistent radii and a return within 8px of the starting centre. Reject two possible moving candidates, stationary rings, insufficient/invalid frames, inconsistent movement, radius change, missing motion receipts or unreasonably large displacement from the original reference.

A **180px** starting search envelope is included only as an intentionally conservative **lab prototype bound**, not an approved printer limit. It corresponds to ~0.58–0.64mm at the observed camera scale. The current provisional selector can inspect candidates displaced by up to `180+175`px while the nozzle is moving at the two extremes; it does not automatically authorize offset writes. **Do not enable printing merely because a moving feature passed this check.** Ooze/reflections attached to the tool can move in exactly the same pattern, and require further validated morphological/photo-identity or supervised verification.

**Stage C — future qualified handoff:** After supervised hardware evidence establishes the physical nozzle identity, the controller could use a per-run, temporary tracked centre as input to PR #29's 12px / two-frame checks and full T0/T1 camera-scale and alignment-validation pipeline. The commissioned reference remains unchanged for the next run; no camera movement or homing changes are silently persisted. Before any future unattended enablement, independently prove that bad homing or physical camera shifts cannot disguise a safety failure. If the shift is too large or not repeatable, fail closed and recommend mechanical check/rehome or re-commissioning.

### Current code

`src/auto_xy_motion_reacquisition_rc16.py` provides **pure Python advisory-only trajectory matching** on separately qualified per-image candidate lists and verified pose receipts. Its return object **always** has `printer_print_authorized: false`, `saved_offsets_modified: false` and `commissioning_modified: false`. It has **no camera acquisition, movement commands, printer hooks or configuration writes**. The pre-existing PR #29 separate source variants and original RC16 controller are unchanged by this branch. `tests/test_rc16_motion_bootstrap_proof.py` covers evidence-positive and deceptive-failure cases.

## Required printer evidence before further integration

- Actual warm/cold bed and nozzle target temperatures, homing events, repeated camera snapshots and T0/T1 nozzle centre shift after each home; record before any saved offset updates.
- Compare shifts within each tool and between tools to distinguish shared camera/homing drift from tool-specific displacement.
- Replay stationary reflections, attached filament blobs, double rings, missing camera frames, one-axis/incorrect motion, abrupt move, invalid homing and unsafe envelope; all must refuse.
- Acquire the four frames at existing anti-backlash positions **in supervised measure-only mode**, with zero changes to active calibration, printer offsets, camera commissioning or print-start authorization. Establish that motion commands and snapshots cannot accidentally leave VAOC active or release a protected held print.
- If >96px initial shifts really occur, diagnose why. Homing repeatability should be independently addressed rather than hidden by a detector acceptance change.

**Status:** Offline geometry proof only. No initial out-of-window camera images from the printer have been captured or validated for this specific case, and no on-printer commissioning tolerance change is approved.
