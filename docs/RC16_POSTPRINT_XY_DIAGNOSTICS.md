# RC16 — optional end-of-print XY drift diagnostics (offline lab only)

Status: OFFLINE prototype. Not installed, not ready for a live printer or unattended prints. The historical version-pinned RC16 controller and installers are unchanged.

## Requested operator experience

Before sending one print, press the future Mainsail macro **AUTO_XY_POSTPRINT_NEXT_ON**. **AUTO_XY_POSTPRINT_NEXT_OFF** clears this one-use request and **AUTO_XY_POSTPRINT_STATUS** reports it. The flag is RAM-only, OFF on restart, and consumed by the next print (including non-eligible print or cancellation), never automatically sticky.

Only a freshly calibrated **independent dual-tool IDEX** print is eligible. SINGLE_TOOL/COPY/MIRROR, AutoXY OFF, unresolved protected-print recovery or a print without fresh trusted initial alignment must be SKIPPED, without changing any offset.

The normal result is:
- Baseline XY error verified before printing.
- Two independent final T0/T1 XY measurements, signed X/Y in mm, plus average, repeatability and drift from start.
- PASS only if **both readings are within ±0.030mm on each axis** and their difference is within ±0.015mm on each axis; otherwise DRIFT_OUT_OF_TOLERANCE, UNSTABLE or NOT_RUN with explanation.
- Print is already manufactured: the check NEVER adjusts offsets, starts a new print, offers automatic retry, or suppresses ordinary native END_PRINT.

## Correct RatOS 2.1 timing

Source confirmed using Rat-OS/RatOS-configuration v2.1.x macros.cfg at GitHub. In END_PRINT:

1. _USER_END_PRINT_BEFORE_HEATERS_OFF runs *before* turning off the heaters and native final retraction.
2. TURN_OFF_HEATERS then _USER_END_PRINT_AFTER_HEATERS_OFF executes *before* _END_PRINT_AFTER_HEATERS_OFF retracts filament and performs its safe Z hop. Cooling a nozzle before this retract can break the existing END_PRINT.
3. **_USER_END_PRINT_PARK** is the preferred future check hook, running *after* native retraction/Z hop and *before* native park, RatOS "Done :)" and IDEX M84. Motor state is therefore not yet invalidated.
4. _USER_END_PRINT_FINISHED runs too late for valid image-space nozzle alignment: IDEX motors are already off.

A future feature may wait a bounded interval (no more than 300 seconds) for naturally cooling nozzles to reach the existing camera-safe thermal envelope, with heaters OFF. Exceeding the bound yields NOT_RUN; do not move a still-hot nozzle to the camera. Record temperatures at both endpoints, as thermal differences influence the measured drift.

The final report must precede RatOS's native Done message and virtual-SD EOF. External integrations may announce print completion independently and are outside AutoXY's control.

## Safety protections required before use

**CANCEL_PRINT also executes END_PRINT.** The hook cannot infer print completion from its invocation. A vetted RC16 protected virtual-SD generated file must have a one-use final marker immediately before its true terminal END_PRINT, bound to the file digest and RAM-only session/nonce. An early CANCEL_PRINT, raw user END_PRINT, stale marker, changed file or invalid motor/heat/pose state must yield NOT_RUN without moving either carriage.

**Printed part remains on the bed.** After a tall print the normal end Z hop is NOT evidence that travelling to the fixed camera is collision safe. A trusted toolpath envelope, finished-part height, carriage/toolchanger route and physically demonstrated clearance must be verified before ANY camera movement. If full safe travel is unavailable, report NOT_RUN; never force a home or move the bed through a print. Do not treat one measured success as future clearance proof.

**End print must not become trapped by a failed diagnostic.** Optical mismatch, camera loss, nozzle goo, invalid VAOC/homing/steppers, offset change, thermal timeout or an exception must be reported and the original RatOS END_PRINT must continue with heater-off, park, motor disable and print-stats completion. No raw M24, resume or manual VAOC authorization is added. Preserve old commissioning and XY/Z saved offsets. After normal M84, the next independent two-tool print still requires a fresh physical home, heatsoak and alignment.

## Implemented, NOT deployed

- src/auto_xy_postprint_rc16_lab.py: pure Python RAM-only next-print arm/off/status, strict print identity binding, unpredictable terminal marker token, cancel/reset cleanup, end-hook physical-clearance/temperature/motor/offset guards, explicit preflight before measuring and state recheck after measurement, two-reading drift classification with four unique T0/T1 camera frame hashes and independent capture timestamps, no-write invariant, mandatory continuation of END_PRINT.
- tests/test_rc16_postprint_lab.py: simulated opt-in, single/COPY/MIRROR skips, untrusted cancellation END_PRINT, stale/missing token, homing/motor invalidation, missing object clearance, high camera temperature, unstable/error measurements, changed offsets, explicit no automatic retry.
- This module DOES NOT contact Klipper, issue G-code or movement, capture camera JPEGs, change print start/end macros, install the final marker in prepared files or control notifications. An offline preflight result is NOT physical clearance approval.

## Remaining implementation and test gates

The future public macros AUTO_XY_POSTPRINT_NEXT_ON/OFF/STATUS need a newly pinned, rollback-safe Klipper controller package; do not include a bare example macro on the printer while its guards/commands are missing. The RC16 protected-file worker needs an atomic final-token binding with a trusted generated file, and the hook must be safely composed with any existing user-defined _USER_END_PRINT_PARK. A physically qualified camera route and controlled final-measurement adapter must be tested first on an empty bed and then at representative print heights. Compare real before/after nozzle images, repeatability, filament ooze, cooling time and print completion/cancel notifications under supervision. Never claim that GitHub tests are a real printer run.

Camera-source integrity: each of the two XY measurements must carry a separate fresh T0 JPEG hash and T1 JPEG hash (four unique SHA256 values total), with independent chronological capture completion at least 0.25 seconds apart and no more than 120 seconds. Reused frames, missing provenance or duplicated camera timestamps yield NOT_RUN, never PASS. These evidence checks are advisory and do not replace physical movement/homing/route verification.

## 22 December 2026 — operator-selected, supervised mechanical clearance option

The owner expressly accepts responsibility for choosing which completed prints are safe for post-print camera travel, and for physically supervising initial trials. Therefore **a separate automated part-height or collision-envelope estimator is not a mandatory precondition for a supervised owner-triggered beta**. Do not repeatedly request site photographs or print heights as a development gate. This changes who assesses finished-part clearance; it does NOT make a collision impossible or certify a route.

The intended next-print Mainsail opt-in must communicate the risk plainly: the owner will inspect the specific proposed part and bed arrangement and explicitly confirm clearance for **that one print only** before it starts. Never interpret general `AUTO_XY_ON`, a remembered approval, an unchanged print file or a restart as consent. In a future live controller the one-use acknowledgement must be tied to the exact protected print identity and same runtime session, and the execution endpoint must verify that the *trusted* consent was issued at the time of arming—not accept a flag invented by an untrusted G-code file.

The offline `PostPrintSession.arm_next(supervised_operator_clearance_ack=True)` now models this acknowledgement. The end-preflight accepts either (a) a fully physically qualified automated clearance receipt or (b) that original **one-use owner acknowledgement** together with a matching active-session receipt. In either case the laboratory preflight returns `printer_motion_authorized=false`; hardware moves are not implemented. The resulting report explicitly distinguishes `clearance_basis=OWNER_SUPERVISED_ACK` from `PHYSICALLY_VERIFIED` and never claims independently proven collision safety from owner choice.

Independent interlocks remain mandatory even when the owner accepts mechanical route responsibility: real completion (not CANCEL_PRINT), same prepared G-code and nonce, freshly homed and still-enabled motors, stable known offsets, no active VAOC or fault, camera temperature limits, commissioned nozzle/camera identity, genuine separately captured T0/T1 frames, bounded end time, ordinary RatOS END_PRINT, and **no saved-offset changes**. A bad or unavailable result must be `NOT_RUN`/`UNSTABLE`, not a fabricated PASS. The owner may report physical-trial findings for code refinement. The actual experimental install must still be separately packaged, source-pinned and rollback-capable, with all active print and file guards intact.

### RatOS VAOC actual travel (22 Dec 2026 review)

Reviewed Rat-OS/RatOS-configuration `v2.1.x/macros/idex/vaoc.cfg`: `_VAOC_START` invokes `_START_VAOC`, whose setup uses `safe_z` and the saved camera `idex_*controlpoint`; `_VAOC_LOAD_TOOL T=...` performs its own Z moves, tool select and final Z positioning at `idex_zcontrolpoint`. `_VAOC_END` restores toolchange settings and exits the camera region, with further Z/XY movement and IDEX single-mode selection. **The native VAOC path does not merely travel horizontally after END_PRINT's normal Z hop.** A selected finished print must have adequate XY and Z travel clearance along the *entire* VAOC route; if an object is tall enough that camera controlpoint Z would intersect it, owner-supervised consent alone cannot stop the geometry from colliding. The operator has accepted responsibility for selecting suitable initial test objects, but the software must still avoid unverified motor states and abort cleanly before initiating VAOC if its preconditions are missing. The future live adapter must never invoke `_VAOC_SET_TOOL`, which writes saved offsets; it may use only the movement and read-only camera commands.
