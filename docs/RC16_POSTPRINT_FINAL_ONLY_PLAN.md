# RC16 PostPrint: final-only two-nozzle XY observation design

Date: 2026-12-30. **Offline exploratory policy only; NOT installed, NOT a live camera-motion release.**

## Engineering decision

The owner confirmed RatOS invokes homing as part of print preparation. The real 15:13 two-tool print finished normally, with native END_PRINT, but postprint refused because an earlier homing event invalidated the old camera reference. Owner's goal is a final alignment measurement, NOT retaining motor enable between prints or adding another pre-model calibration. The signed postprint command remains directly BEFORE unchanged native END_PRINT, and RatOS still switches motors off at the end of every print.

**Use independent final XY alignment and repeatability, NOT an untrustworthy comparison against the before-homing preprint camera reading.** Report final absolute error of T1 relative to T0 from 2 fresh independent T0/T1/T0 camera readings, plus repeat delta, or NOT_RUN. Set drift_since_print_start_mm=null and preprint_baseline_comparable=false. Earlier homing invalidates comparison to start but not necessarily ability to make a NEW independent final measurement when axes are currently homed and every monitored motor is enabled. Do not infer that RatOS universally prohibits VAOC while a print is active: the current adapter in fact demands printing+active SD, but it has never reached motion in owner's physical trials. Native VAOC macro state restrictions remain to be qualified.

## Strict protections retained

Normal original protected RC16 preprint calibration and start permissions stay unmodified. The optional final measurement must verify the exact opted-in independent T0/T1 protected source/nonce/fingerprint, both signed markers, active virtual SD, currently homed XYZ plus *all monitored motion steppers enabled*, no active homing, active cancellation or unexpected motion event after the signed model-printing boundary, native VAOC idle, original untouched END_PRINT next, saved XY/Z offsets unchanged, commissioned camera/valid matrix, thermal/ooze caps and owner-acknowledged safe finished-part travel. Any motor disable or rehome DURING measurement must immediately invalidate the camera measurement and stop further moves. No manual M24/RESUME, file substitution, offset correction, rehome bypass, restart or false print authorization.

Camera observation is two independent fresh T0/T1/T0 readings, matching distinct JPEG captures, no reused hashes, verified camera return/scatter and native VAOC exit. Valid final-only outcome is FINAL_ALIGNMENT_IN_TOLERANCE, FINAL_ALIGNMENT_OUT_OF_TOLERANCE, or UNSTABLE (otherwise NOT_RUN). Normal RatOS END_PRINT turns motors off *after* the diagnostic returns. Genuine Klipper emergencies may stop file execution and cannot guarantee native cleanup.

## Existing technical release blockers

Current src/auto_xy_postprint_inline_motion_rc16.py latches _motion_invalid after any postcalibration home, so it refuses even an independently observed absolute final measurement. src/auto_xy_postprint_measure_rc16_lab.py.read_verified_start insists the ORIGINAL preprint motor signature and _vision_session_invalid remain unchanged and reads final_error_mm from the earlier report; src/auto_xy_postprint_supervised_rc16_lab.py and PostPrintSession.finish compute a start-to-post drift comparison. Simply turning off _motion_invalid would defeat those assumptions. Need source-backed split between old drift-validity and freshly qualified final-only camera evidence with honest output labels. Confirm native RatOS _VAOC_START, _VAOC_END, _VAOC_LOAD_TOOL entry preconditions, exact safe travel and tool/pose return before any camera installation.

## Code and tests this iteration

New src/auto_xy_postprint_final_only_policy_rc16.py is a PURE, offline, side-effect-free 23-key live-evidence acceptance policy. It explicitly yields postprint_motion_authorized=false and printer_print_authorized=false. Separate classify_final_only returns only numerical absolute final XY, independent image and exit proof required. New tests/test_rc16_postprint_final_only_policy.py exercises wrong nonce, missing homing, one disabled stepper, unknown motor-monitor coverage, post-model home/off, cancellation, active VAOC, source trust, camera thermal, operator ack, bad/no images, NaN, unstable or out-of-tolerance readings, and Python3.9 syntax. No printer or camera motion.

## Next substantial engineering phase

Audit actual RatOS VAOC macro readiness with user's active config; refactor authenticated controller and camera adapter together, preserving original start gate, original END_PRINT, all offsets and one-shot owner opt-in; add source-pinned disposable Klipper and worker tests for camera motion/cooling/native exit/failure/no-print bypass, rollback, and proven source statuses. Do not issue installer until complete integrated offline review. Owner's prior physical trials already justify why final-only measurement should not depend on old homing epoch. This branch does NOT change the installed printer.