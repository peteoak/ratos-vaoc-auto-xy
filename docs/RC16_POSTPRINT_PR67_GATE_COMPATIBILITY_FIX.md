# RC16 PR67 postprint camera gate-state compatibility hotfix

## Owner's physical evidence, 31 December 2026

The owner used the Mainsail macro button for `AUTO_XY_POSTPRINT_NEXT_ON`. The print finished normally at 21:57, and the console explicitly showed the one-use protected terminal marker had been accepted. The optional camera refused:

`AutoXY postprint NOT RUN: PostPrintCameraRefused: Unsupported gate runtime state _motion_x_zero. Continuing ORIGINAL RatOS END_PRINT.`

RatOS completed its original `END_PRINT`. **No postprint image/XY alignment was obtained.** The print's successful terminal-marker binding establishes that the owner's BUTTON DID arm the one-print postprint flow; `config/auto_xy_postprint_rc16.cfg` already defines:

```ini
[gcode_macro AUTO_XY_POSTPRINT_NEXT_ON]
gcode:
    AUTOXY_POSTPRINT_NEXT_ON ACK=1
```

The macro button **automatically supplies ACK=1**. The user does **not** need to type it manually when using that button. The name without `AUTO_` (`AUTOXY_POSTPRINT_NEXT_ON`) is the internal Klipper extension command requiring the parameter; the name with `AUTO_XY_` is the existing Mainsail macro wrapper. Earlier assistant incorrectly told the owner the button command without `ACK=1` would be rejected without distinguishing the two names; do not repeat that mistake.

## Root cause and correction

In `src/auto_xy_postprint_final_only_camera_rc16.py`, `REQUIRED_GATE_ATTRS` incorrectly included `_motion_x_zero` and `_scale_axis_baselines`, both fields **ABSENT** from the authoritative installed-controller source `src/auto_xy_gate.py`. They were inherited from an experimental camera lab and needlessly treated as production gate state. The adapter checked their presence **before any native VAOC motion**; this is why it always refused with `Unsupported gate runtime state _motion_x_zero`. If that one were bypassed, the next one would also refuse. Neither field is referenced by the actual gate controller. The hotfix removes both from the required attribute set and deletes their assignments. All actual gate state (including original camera report and `_vision_session_invalid`) and full current motor/source/cancel/offset safety checks are retained; original native RatOS `END_PRINT` remains unchanged.

The tests were previously using a mock gate with these two synthetic attributes, masking the actual incompatibility. Revised mocks omit them and require a complete simulated two-camera, native VAOC enter/exit, no-offset-change outcome with exact original field restoration. Regression test specifically parses `src/auto_xy_gate.py` to require every adapter-required gate attribute really exists.

## Single-file safe update

`scripts/rc16_postprint_pr67_gate_hotfix.py` replaces **ONLY** existing optional `/home/pi/auto_xy/klipper/auto_xy_postprint_final_only_camera_rc16.py`, pinned old PR67 Git blob `30c14b7936d11075dc29ac81213e928c0b45b8bb` -> new reviewed blob `ea2930d7d49b3be44accadbe488c4616bb375f91`. It refuses unknown custom source edits or a different postprint release. It also checks exact existing PR67 optional addon, original protected handoff, source worker, and four other helper module hashes. It does not update original `printer.cfg`, original RatOS `END_PRINT`, protected start gate, saved nozzle offsets, camera commissioning or printed G-code. It creates a private 0700 backup directory with 0600 exact receipt, prompts interactively for sudo before writes, replaces the single source, restarts Klipper using the owner's established interactive `sudo systemctl restart klipper`, verifies a new stable service generation and original protected runtime, and provides receipt-backed rollback with source hashes. Owner remains responsible for holding the printer idle and preventing new prints during maintenance. Optical measurement remains a **supervised trial**, not a physically proven success.

Read-only check then install when exact eligible:
```bash
mkdir -p /home/pi/AutoXY_Diagnostics
REV=REVIEWED_MERGE_COMMIT
curl -fL --retry 3 \
  "https://raw.githubusercontent.com/peteoak/ratos-vaoc-auto-xy/$REV/scripts/rc16_postprint_pr67_gate_hotfix.py" \
  -o /home/pi/AutoXY_Diagnostics/rc16_postprint_pr67_gate_hotfix.py
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_pr67_gate_hotfix.py check
# Expected: READY_FOR_SUPERVISED_PR67_GATE_FIX
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_pr67_gate_hotfix.py install --ack-idle-maintenance-window
# Expected: NEW_RUNTIME_VERIFIED
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_pr67_gate_hotfix.py status
# Expected: PR67_GATE_CAMERA_HELPER_FIXED
```

One selected print afterward: click existing **AUTO_XY_POSTPRINT_NEXT_ON** macro button (which already sends `AUTOXY_POSTPRINT_NEXT_ON ACK=1` internally). No separate manual console acknowledgement is needed. The end-print camera will attempt the two independently observed T0/T1/T0 runs, or emit the next specific `NOT_RUN` reason, then normal RatOS completion.

If rollback is necessary, with the actual receipt returned by the installer:

```bash
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_pr67_gate_hotfix.py rollback \
  --ack-idle-maintenance-window \
  --receipt /home/pi/AutoXY_Postprint_RC16_Backups/pr67-final-only-gate-hotfix-ACTUAL/receipt.json
```

Do not invent the actual receipt location; use the real path. Do not manually alter source fields, bypass a refused install, or issue a postprint success token. Offline automated tests are not a real nozzle camera test.
