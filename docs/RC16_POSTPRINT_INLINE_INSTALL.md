# RC16 — single-command inline PostPrint upgrade and rollback

**29 December 2026 | versioned candidate, offline source acceptance.** This replaces the experimental PostPrint terminal completion wrapper and print-finish hook. It does not change the protected original AutoXY start architecture, printer.cfg, SAVE_CONFIG, nozzle XY/Z offsets, camera calibration, or the native RatOS END_PRINT/CANCEL_PRINT definitions.

## Why this replacement

Owner's real printer v2.3 addon and PR57 M73 worker patch were installed; diagnostic attempts produced `Untrusted/stale postprint success token` and later `One-print optical diagnostic was not armed at verified print start`. The wrapper and its extra state machine can invalidate a normal print's ending, including expected preprint homing. The owner requested the simpler generated-file approach: inject one authenticated `AUTOXY_POSTPRINT_MEASURE` command *immediately before* an otherwise intact original `END_PRINT`, leaving the normal Orca `M73 P100` in its original position **after END_PRINT**.

## Included source

- `src/tools/rc16_postprint_inline_rc16.py`: strict low-priority worker sealer; original protected six-gate stage, processed RatOS IDEX header and unique final END_PRINT, at most one bounded final Orca M73, unchanged original source. A new 64-hex nonce command is injected before the original END_PRINT in a generated unselected file, SHA/fingerprint validated atomically. No G-code execution.
- `src/auto_xy_postprint_inline_runtime_rc16.py`: on-Klipper optional addon. Owns only explicit NEXT_ON/NEXT_OFF/STATUS and the new inline `AUTOXY_POSTPRINT_MEASURE`; CANCEL_PRINT is watched for diagnostic safety. It NEVER intercepts native `_USER_END_PRINT_PARK`, `AUTOXY_PRINT_FINISH_GATE`, RatOS `END_PRINT` or the six protected AutoXY start gates. A one-use selected-job reservation persists through *normal* pre-print homing/heatsoak/camera calibration, and is refused for any second print, unexpected post-calibration motor-off/rehome, cancellation, SD file switch, invalid source SHA/fingerprint/nonce/position or operator OFF. Actual 2-readings VAOC/camera diagnostic only on physical owner-acknowledged safe low-profile independent T0/T1 print. It turns off heaters and waits for documented camera temperature band within a timeout, never writes saved offsets, never automatically retries or authorises a print. Expected diagnostic refusal logs NOT_RUN and returns; the NEXT instruction in the unmodified generated file is native RatOS END_PRINT. Emergency Klipper abort remains an emergency and cannot guarantee future G-code execution.
- Original reviewed `src/auto_xy_ratos_handoff_rc16_postprint.py` is left installed untouched. New addon also accepts the explicit file-open callbacks in the known PR58 revision as a no-op; either handoff source must match its exact Git blob. Original low-priority prepare worker remains untouched; it already supports the same source-only `postprint_seal` action and registry hashes.

## One-file operator-controlled installer

`scripts/rc16_postprint_inline_upgrade.py` offers just four actions: read-only `check`, `install`, read-only `status`, and private-receipt `rollback`. It source-pins exactly TWO installed destinations:

`/home/pi/auto_xy/klipper/auto_xy_postprint_rc16.py` and `/home/pi/auto_xy/workers/rc16_postprint_terminal_lab.py`.

Exact old installed blobs are v2.3 addon `5d53d135e5e08ae70100f2b23ec03c51876de675` and confirmed PR57 M73 worker `bff64e494cf4380bb482f1fe8178986775a12289`. The installer accepts only the two reviewed handoff variants, v2.3 `d073b459a14388629894437516516c408052b640` and PR58 `71cc8cea1655fa0c76c3a32f929519067352f914`, while leaving either intact. It refuses any unknown modifications, symlinks, hardlinks, mismatched old/new code, protected handoff/SD/resume, camera/VAOC, saved AutoXY faults, active or still-selected virtual-SD files, missing `heater_bed.control`, or opt-in still armed. The operator owns physical idle and no new print starts during installation.

On a successful check, it privately backs up both originals and all file modes in a new 0700 directory with a 0600 durable receipt. Install requires a real SSH terminal and interactive `sudo -v` **before** changing files; it uses the established `sudo systemctl restart klipper` (never `sudo -n`) and proves a NEW stable running service generation and a real Moonraker reload with inline command registered, protected SD/resume and cancel guards healthy, heater PID control loaded and both native end/finish hooks not replaced. Unknown failures refuse and attempt exact-original restore/restart. Receipt rollback refuses owner-edited sources and verifies both original hashes. No factory RatOS macros, original printer.cfg/SAVE_CONFIG or saved offsets touched.

## Automated acceptance matrix

Offline Python3.9 syntax and all tests must pass; tests cover real temporary generated protected print, inline position + original END_PRINT/M73 preservation, nonce/sha/fingerprint failures, unsafe terminal rejection, actual external Python worker subprocess and registry, normal homing preserving one-shot opt-in, late homing/cancel/SD swap/next-off/double command refusing diagnostic, expected error returning normally without calling END_PRINT, private transactional code install/rollback including partial failure, no changes to printer.cfg/offset sidecar, no sudo -n, and loaded native status checks. All tests use mocked service/VAOC cameras: they are not physical printer verification.

## Actual owner sequence (only after merge + pinned release acceptance)

1. Do not start another experimental postprint print; ensure physical print has ended or supervise normal Mainsail Cancel Print if still active, verify heater targets are off, and `AUTO_XY_POSTPRINT_NEXT_OFF`.
2. Download the ONE reviewed installer at an immutable GitHub commit and run its READ-ONLY `check` — expected `READY_FOR_SUPERVISED_INLINE_UPGRADE`.
3. With the owner maintaining a no-new-prints idle maintenance window, run `install --ack-idle-maintenance-window` in interactive SSH, entering sudo password privately when asked; require `NEW_RUNTIME_VERIFIED`, preserve private receipt.
4. Run `status` (read only), expected `INLINE_UPGRADE_ALREADY_PRESENT`, protected runtime `INLINE_RUNTIME_IDLE_PROTECTED`, no postprint NEXT armed.
5. If an actual partial failure occurs, inspect emitted phase and receipt rather than repeat; use only that exact receipt for supervised `rollback --ack-idle-maintenance-window` when needed.
6. Only afterward select one low-profile independent two-tool print with a physically safe VAOC path, arm NEXT_ON once and supervise camera motion; no claim of physical qualification before observed results.

Release commit/commands are filled in AFTER the full reviewed CI and merge. **Do not use branch or placeholder commit as an installation command.**