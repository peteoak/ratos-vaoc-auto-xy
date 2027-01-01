# RC16 protected AutoXY recovery popup: actual calibration numbers and operator path

## 1 January 2027 — owner real failure

Owner read-only diagnostic captured newest 2027-01-01 05:47 print report `20270101-054717_print`:
- `status=FAILED_DO_NOT_PRINT`, `mode=PRINT`.
- `Camera scale fit/zero repeatability failed (0.0066/0.0369 mm)`.
- Existing `self.tol=.030 mm` threshold from RC16 calibration logic: fit=0.0066 PASS, zero-position agreement=0.0369 FAIL (excess=0.0069mm). **Not** a direct nozzle-to-nozzle XY alignment measurement.
- `rollback=DEFERRED: trusted current saved offsets retained for one ACTIVE-VAOC retry`; no automatic offset modification implied.
- Owner had to intervene using manual VAOC; existing Mainsail recovery popup hid the diagnostic numbers by reducing them to 'Camera scale or position repeatability failed'.

## Code correction

Versioned `src/auto_xy_gate_rc16_recovery_detail.py` is an exact copy of authoritative `src/auto_xy_gate_rc16.py` with **ONLY UI presentation methods** changed: `_protected_failure_description` parses numerical scale fit/zero disagreement from the trusted recorded error and reports tool T0/T1 when the latest `calibrations[]` record supplies it, both measured values, PASS/FAIL, the real configured tolerance, whether this is a camera-repeatability vs T0/T1 offset problem, and next checks without fabricating a mechanical cause. Other known failures now retain their actual recorded bounded reason instead of generic wording. Malformed/non-finite numbers fall back to short bounded text; no direct G-code or Klipper commands may be generated from the failure string. `_protected_retry_explanation` is display-only: if the existing state machine offered one guarded retry, label it; if the retry was already used, explicitly explain that; otherwise state that no safely verified same-print automatic retry is available and native manual VAOC/cancel remain the authorized choices. Both initial manual and retry popup pages include the explanation.

**No changes** to print-start calibration, scale/zero tolerance (.030 mm), hardware motion, camera view, protected six-gate print/hold/retry authorization or manual accept, original RatOS END_PRINT, postprint XY reporting, saved offsets, auto acknowledgement, or printer release. The existing original `src/auto_xy_gate_rc16.py` remains SHA-identical to its published release; RC15 `src/auto_xy_gate.py` also remains untouched, preserving old release manifests/tests.

## Exact source install

One-file script `scripts/rc16_recovery_popup_detail_upgrade.py` permits upgrade only if the owner-installed `/home/pi/auto_xy/klipper/auto_xy_gate.py` SHA/Git blob is exactly the authoritative RC16 `f5649a22d754c3a4901faf59d7af73440dde1c0f` (and unchanged original protected handoff and worker sources); otherwise **refuse** rather than overwrite an unknown owner version. The edited source is pinned to a second exact Git blob. The existing post-print addon and any PR69/70 state are untouched. The installer verifies Klipper idle/protected status, requires the owner's idle maintenance acknowledgement, prompts for interactive sudo before writes, creates a private original-source backup with 0700 directory and 0600 receipt, writes only the gate extension file using atomic replace, restarts via owner-established interactive `sudo systemctl restart klipper`, checks a new stable process/service generation and loaded protected runtime, and automatically restores original source+service on an unsuccessful install. Receipt-backed rollback remains available; do not guess the receipt path.

**Offline** mock tests cover the real 0.0066/0.0369 failure, fit-pass zero-fail and reversed case, malformed reports, user message safety and actual Mainsail retry/manual buttons. They also check exact source install/rollback, no postprint modification, saved offsets unchanged and failed new service rollback. No printer changes or real UI test have been performed by GitHub updates.

## Operator commands after reviewed merge

```bash
mkdir -p /home/pi/AutoXY_Diagnostics
REV=REVIEWED_MERGE_SHA
curl -fL --retry 3 "https://raw.githubusercontent.com/peteoak/ratos-vaoc-auto-xy/$REV/scripts/rc16_recovery_popup_detail_upgrade.py" -o /home/pi/AutoXY_Diagnostics/rc16_recovery_popup_detail_upgrade.py
python3 -B /home/pi/AutoXY_Diagnostics/rc16_recovery_popup_detail_upgrade.py check
# Expected READY_FOR_RECOVERY_POPUP_DETAIL_UPGRADE
python3 -B /home/pi/AutoXY_Diagnostics/rc16_recovery_popup_detail_upgrade.py install --ack-idle-maintenance-window
# Expected NEW_RUNTIME_VERIFIED with exact private receipt
python3 -B /home/pi/AutoXY_Diagnostics/rc16_recovery_popup_detail_upgrade.py status
# Expected RECOVERY_POPUP_DETAIL_SOURCE_INSTALLED
```

If the check refuses due to a locally edited or alternative controller source, stop. Do NOT force, relink, or overwrite. An alternative installed SHA then needs targeted review, not blind rollout. The known last user's print may have manually completed through VAOC; do not claim this code is installed or tested on the printer until owner confirms.
