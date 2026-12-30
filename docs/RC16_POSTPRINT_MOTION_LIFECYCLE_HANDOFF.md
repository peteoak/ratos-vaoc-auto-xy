# RC16 optional postprint — distinguish RatOS startup from genuine post-calibration motor events

## 30 December 2026, last real printer evidence

Owner's **physical print completed at 14:03**. Mainsail console in order showed `AutoXY postprint NOT RUN: Post-calibration motor/cancel guard invalidated. Continuing ORIGINAL RatOS END_PRINT.` followed by RatOS's normal cleanup, `RatOS: Done :)`, extruder sync, shaper and chamber-filter sequence, then `Done printing file`. This establishes the previous PR61 footer-aware inline command was reached, and unlike old completion-wrapper, did not stop normal END_PRINT. It does **not** establish postprint camera movement, any final XY optical result, or the cause of the boolean event. Earlier physical PR61 was installed by the owner. No new code from this iteration is installed until owner explicitly runs a reviewed installer and confirms success.

## Actual code defect and diagnostic limitation

Reviewed `src/auto_xy_gate.py` sets `_protected_session.phase='FINISHING'` in `cmd_AUTOXY_PRINT_FINISH_GATE`, before the native RatOS post-bed Beacon and hotend startup is complete. The PR61 postprint addon in `src/auto_xy_postprint_inline_footer_rc16.py` handles `homing:home_rails_begin` and `stepper_enable:motor_off`: when phase is FINISHING it sets `_motion_invalid=True` without recording **which** event or whether it occurred during normal RatOS final startup, during actual model printing, or after. The final postprint inline command refuses on this latched boolean. Neither the logs at 14:03 nor the previous source contain a historical provenance timestamp, so we **cannot claim** a specific actual startup motor-off, rehome, cancel or exact time caused this refusal. We also must not simply clear the flag: any real motor disable or rehome after camera XY calibration can invalidate the reference even if the printing startup re-enables the motors.

## New authenticated printing-start boundary

The original low-priority source processor remains untouched. A versioned separate `src/tools/rc16_postprint_inline_lifecycle_rc16.py` appends exactly **one** `AUTOXY_POSTPRINT_PRINTING_BEGAN TOKEN=<64-hex nonce>` immediately after the **sixth protected AutoXY FINISH gate** inside generated, unopened independent T0/T1 G-code, while still inserting one existing signed `AUTOXY_POSTPRINT_MEASURE TOKEN=<same nonce>` directly BEFORE the unchanged original RatOS END_PRINT. Optional trailing Orca M73 after END_PRINT and all user G-code remain unchanged. The worker is a short-lived separate process using existing safe path, fingerprint, SHA and registry pin checks. Its new source is not on the printer until explicitly installed.

New versioned `src/auto_xy_postprint_inline_motion_rc16.py` adds the strictly scoped `AUTOXY_POSTPRINT_PRINTING_BEGAN` G-code handler. It only accepts the one-use nonce in the currently selected, active, registered protected six-gate printing file with matching path, fingerprint and near-start-byte offset; the signed marker is checked in a bounded read-only prefix scan, never rescanning the whole 512MB file on the Klipper reactor. It records the **first actual processed model-file boundary** as `printing_began=True`. It tracks home/stepper-disable events after the protected camera session enters AUTO_VERIFIED, MANUAL_AUTHORIZED, GUARD_CONSUMED or FINISHING with exact event type and protected phase; events before printing boundary are `startup_motion_event`, afterward `poststart_motion_event`. Ordinary homing during PREPARING (before calibration reference) does not invalidate. **Events after camera calibration are NEVER automatically cleared**, even if they occurred during the native startup. They still cause the optional camera diagnostic to SKIP with a specific event name. That is intentional safety; if a genuine startup rehome/motor-off occurred, a new camera baseline would be required to attribute later drift accurately. No saved nozzle offsets are written, no automatic bypass, motion or extra print permission introduced.

At final signed endpoint, the optional measurement requires authenticated print-start marker already executed, valid file/source and byte-offset proof, original same-print camera status and motor signature, no after-calibration motion event, no cancel/OFF and one-use owner collision-clearance acknowledgement. Any expected diagnostic refusal reports NOT_RUN and returns so **original RatOS END_PRINT** runs next. Klipper emergency shutdown cannot guarantee continuation. The separate active/nozzle-temperature checks and VAOC two-frame camera worker remain unchanged.

## One-install, exact rollback plan

`scripts/rc16_postprint_motion_lifecycle_upgrade.py` is a standalone one-download/one-install supervized upgrade with read-only `check`/`status`, `install --ack-idle-maintenance-window`, and private exact-receipt `rollback` if needed. Exactly two old reviewed sources must be present: `/home/pi/auto_xy/klipper/auto_xy_postprint_rc16.py` Git blob `5d64b029070991c48eb1d789253366129cb029c6` (PR61 addon) and `/home/pi/auto_xy/workers/rc16_postprint_terminal_lab.py` Git blob `b24ff8ffe6331eb31cb8c8779c895991efd9c6e6` (PR59 inline sealer). Reviewed v2.3 or PR58 original protected coordinator is accepted UNCHANGED. The two new source blob pins (to be finalized after review) are `07f1a4e7ce3b410f91cfbee54fac1f77bd1ddc12` (event provenance addon) and `93929e2db9a7974612db673ac65fbfad27f8390b` (worker marker sealer). The candidate sources are fetched by immutable GitHub SHA, not mutable branch head. Any unknown owner-edited or partial files refuse; PR58 handoff, `printer.cfg` and SAVE_CONFIG block, RatOS native END_PRINT/CANCEL, saved nozzle offsets and camera calibration never modified.

Read-only preflight requires verified loaded PR61 inline addon, original SD/resume/cancel guards active, Klipper ready, heater bed PID config present, no active/paused/error print, virtual SD not active (retained inactive previous filename permitted), VAOC idle, NEXT disarmed, saved fault flags clear and no unsafe source SHA. Install demands operator physically keeps printer idle and prevents new print starts, asks for interactive `sudo -v` BEFORE writes, creates private 0700 source backups and 0600 durable phase receipt, exact-source atomic replacements, owner-established `sudo systemctl restart klipper` with password prompt, NEW stable running Klipper generation and loaded `printing_start_marker=AUTHENTICATED_PRINTING_BEGAN_V1` runtime plus unchanged protected guards. If failed, restore BOTH exact source originals with second service restart and verify original PR61 runtime. Never silently bypass failed guard/actual print or overwrite unknown private edits.

## Offline qualification and physical release boundary

`tests/test_rc16_postprint_inline_motion_lifecycle.py` covers valid two signed marker insertions, original END_PRINT/M73, normal PREPARING homing, real after-calibration startup event latching and precise reporting, poststart rehome, duplicate marker, wrong nonce, too-early console command, owner file tamper and Python3.9 syntax. `tests/test_rc16_postprint_inline_lifecycle_external_worker.py` runs the actual external Python file worker in isolated tempdir, exercises generated registry hash+ordered two markers and unsafe tail refusal. `tests/test_rc16_postprint_motion_lifecycle_upgrade.py` uses reviewed Git source bytes in disposable filesystem with fake Moonraker/sudo/systemd to verify exact two-file atomic install, private source backup/rollback and recovery after failed restart, unknown owner edits and corrupt private backup refusal, native END_PRINT and offsets untouched, active/paused refusal and verified new loaded runtime identity.

**These are automated offline tests only**. Final merge/release commands require passing reviewed CI. After on-printer installation, the next owner trial remains supervised and collision-safe. If it reports a genuine postcalibration motor disable/rehome during RatOS startup, the correct subsequent work is to review that exact event with the owner and possibly add an opt-in fresh pre-model camera baseline, not suppress protection. Until then, POSTPRINT is diagnostic-only, not commissioned.
## 30 December 2026 — PR #62 MERGED, single owner-supervised source-pinned 2-file upgrade

Reviewed branch head `015585e5da3352be846f6525373a75098e1740f0` passed **1064 offline automated Python tests, 5 skipped, zero failures** in GitHub AutoXY RC15 dev5 offline review run 52653387422, job 162943848758. Separate historical `.github/workflows/rc16-development.yml` remains failing; do not claim all workflows green. PR #62 merged via a TRUE merge at immutable main Git SHA `7687792139ff81af87fa3d64f90e23bbb9e0bccb`, retaining immutable source candidate commit `2a2d0a44c02dd5f8b96dc91628207be42facd0d2` (reviewed Git blobs `07f1a4e7ce3b410f91cfbee54fac1f77bd1ddc12` postprint optional addon, `93929e2db9a7974612db673ac65fbfad27f8390b` low-priority worker). Installer Git blob `367a4612ff6b0a59f9fb5c6e670b6e2aa2d9446d`. No owner printer source has been changed by this merge; no real camera postprint measurement yet.

### 1. Owner state and READ-ONLY download/check

The prior 14:03 print finished normally with original RatOS END_PRINT but skipped optical diagnostic. Ensure physical printer is now idle, all heater targets OFF, no selected print active/paused, original handoff healthy and optional NEXT OFF. If still armed, send normal Mainsail `AUTO_XY_POSTPRINT_NEXT_OFF` (not G-code bypass, SD reset, raw END_PRINT or manual nonce).

```bash
mkdir -p /home/pi/AutoXY_Diagnostics
curl -fL --retry 3 \
  https://raw.githubusercontent.com/peteoak/ratos-vaoc-auto-xy/7687792139ff81af87fa3d64f90e23bbb9e0bccb/scripts/rc16_postprint_motion_lifecycle_upgrade.py \
  -o /home/pi/AutoXY_Diagnostics/rc16_postprint_motion_lifecycle_upgrade.py
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_motion_lifecycle_upgrade.py check
```

Expected `READY_FOR_SUPERVISED_MOTION_LIFECYCLE_FIX`, `files=2`, `runtime=SIGNED_TERMINAL_RUNTIME_IDLE_PROTECTED`, read-only no change. The installer recognises ONLY currently reviewed PR61 addon+PR59 inline worker old Git blobs and approved v2.3 or PR58 handoff. If refused, do not bypass or run install; preserve exact reason.

### 2. One supervised install, only after successful READ-ONLY check

Owner maintains no new prints and physical idle during whole source backup, replacement, Klipper restart and runtime verification; interactive SSH sudo password support required.

```bash
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_motion_lifecycle_upgrade.py install \
  --ack-idle-maintenance-window
```

Expected `NEW_RUNTIME_VERIFIED`, `source_state=POST_START_LIFECYCLE_SOURCES_VERIFIED`, a private exact `inline-motion-two-files-.../receipt.json` location. Two source files only; no changes to printer.cfg, original RatOS END_PRINT, protected handoff, saved nozzle XY/Z offsets, camera or calibration. Uses interactive `sudo -v` BEFORE sources are modified and exact `sudo systemctl restart klipper` password prompt (not sudo -n), then confirms a NEW stable Klipper service generation and original SD/resume/cancel/heater PID guards. An install source/runtime pass is NOT a physical camera alignment pass.

### 3. Read-only post-install status

```bash
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_motion_lifecycle_upgrade.py status
```

Expected `MOTION_LIFECYCLE_ALREADY_PRESENT` and `runtime=POST_START_LIFECYCLE_IDLE_PROTECTED` with live `printing_start_marker=AUTHENTICATED_PRINTING_BEGAN_V1`, while NEXT OFF. If any gate refused, no new print.

### 4. Exact receipt rollback only on actual recovery need

Inspect receipt and returned phase first: automatic rollback may have already restored both sources. When exact manual rollback is necessary with owner-confirmed physical idle, use the ACTUAL receipt path emitted on installation:

```bash
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_motion_lifecycle_upgrade.py rollback \
  --ack-idle-maintenance-window \
  --receipt /home/pi/AutoXY_Postprint_RC16_Backups/inline-motion-two-files-ACTUAL/receipt.json
```

Replace the placeholder with the REAL private directory; do not use old PR59/PR61 receipts. Rollback restores exact previous PR61 addon and PR59 inline worker, original protected handoff and all printer settings untouched. `--ack-offline-recovery` is reserved only for Klipper unavailable and independent owner proof of physical idle, not known active/paused/error print.

### 5. One future supervised physical diagnostic if new sources installed

The new authenticated print-began G-code marker runs after the sixth protected AutoXY gate; the source records exact `startup_motion_event` vs `poststart_motion_event` and preserves real after-calibration homing/stepper disabling as optical NOT_RUN. Choose a low-profile independent 2-tool print with owner-verified camera travel clearance, opt in once with the existing Mainsail NEXT_ON macro, then start normally. The Mainsail console should show either a valid two-reading alignment result OR a **specific** event reason. A genuine after-calibration motor disable/rehome requires a fresh before-model camera reference/engineering review; the release does not suppress that event or guarantee a successful postprint measurement. Actual hardware measurement remains UNVERIFIED.