# RC16 supervised postprint — native Klipper startup-order qualification

**23 December 2026. This is a source-only, offline-tested development candidate. It is not installed on the RatRig and must not be treated as a released installer or physical printer verification.**

## Problem

RatOS/Klipper `klippy:ready` event callbacks are registered by each module as it loads. With an extra enabled in a separate include, a future package cannot safely assume the optional postprint addon's callback executes only *after* the RC16 protected handoff's callback. The previous postprint addon unconditionally required `handoff.installed == True` at its first ready callback. If the addon ran first, it would refuse startup even when the original protected handoff was healthy and about to initialize. This is a real **source-order integration risk**, not a proven explanation for the owner's December 22 failed installer: historical log queries were incomplete and did not tie an exception to that attempt.

## Source-only design

`src/auto_xy_postprint_rc16.py` now records the first ready event, waits safely when the protected handoff has not installed its original SD/resume guards, and exposes a dedicated `on_protected_handoff_armed()` callback. The addon MUST NOT claim `hook_installed` or take command ownership during this waiting period. It publishes a read-only `ready_phase` in its Klipper status:

- `NOT_READY`: no ready event yet.
- `DISABLED_BY_CONFIG`: extension disabled.
- `WAITING_FOR_PROTECTED_HANDOFF_READY`: addon received ready before handoff and is disarmed.
- `INSTALLING_HANDLERS`: installing inherited macros and native CANCEL_PRINT interposer.
- `HANDLERS_ARMED`: both original SD/resume guards and optional hooks verified.
- `HOOK_REGISTRATION_REFUSED`: handler installation failed. The original handlers are restored by the existing exception path, and `hook_installed` remains false.

`src/auto_xy_ratos_handoff_rc16_postprint.py` notifies the addon **only after** completing the original reviewed `PROCESS_GCODE_FILE`, `SDCARD_PRINT_FILE_BASE`, M23/M24/M26 and Python SD/resume API interceptions and setting `installed=True`. If the protected handoff finishes first, the addon waits for its own Klipper ready callback; if the addon runs first, it waits until the handoff notification; duplicate notifications do not wrap G-code twice.

The original disabled/uninstalled case is unchanged: no postprint object means no additional hook registration, and protected RC16 SD/resume guards remain active.

## Offline test boundaries

`tests/test_rc16_postprint_ready_order.py` models native Klipper command registration and cancellation ownership. `tests/test_rc16_postprint_actual_handoff_ready.py` invokes the **actual proposed handoff `on_ready()`** against a temporary registry and fake RatOS vSD, asserting both ready-event orders, handler idempotence, missing original process command, absent worker executable, disabled postprint and original native END_PRINT unchanged. Neither suite starts Klipper or a physical print.

A future corrected exact-source transactional installer must validate runtime `ready_phase=HANDLERS_ARMED`, existing `handoff.armed`, `handoff.sd_api_guarded`, `handoff.resume_api_guarded`, and cancellation guard healthy before reporting installation success. On any failure it must record source restoration separately from service restart as in PR45. It MUST NOT reuse the previous, failed PR40 installer. Initial owner-supervised mechanical test remains required after a complete separate release.

The owner previously confirmed original filesystem rollback and **13/13 active production AutoXY checks** after the failed installation. No new owner commands, repeat logs, or hardware movement are necessary for this source-only development.

## Registration-error regression discovered during this acceptance work

The first end-to-end CI run revealed a **real second fault**: when Klipper refused registration of the second optional command, the addon attempted to restore handlers by calling the **same** `register_command` API. A persistent failure for that name caused rollback to raise before restoring the previously wrapped native hook, leaving an inconsistent command table within the failing startup. This is a demonstrated source-code test defect, not evidence that the owner's historical December 22 installer encountered it.

The revised addon records the exact native handler and its proposed wrapper for each command, and on a registration error attempts restoration for every affected handler. When the normal registration API continues to reject the restore, it may use the **same verified** shared Klipper `ready_gcode_handlers is gcode_handlers` mapping only if the current slot is empty, still owned by this addon, or already owned by the saved original native handler. It refuses to overwrite a third-party handler. The original command's identity is rechecked after restoration. Tests inject a repeating failure on the second hook and assert that both original handlers and native `CANCEL_PRINT`/END_PRINT remain owned by their original implementations. A future installer must refuse start if any native command restoration cannot be proved.

A second fault-injection exposed the need to validate the **shared Klipper dispatch layout before deregistering any native command**. The addon's startup now verifies that `ready_gcode_handlers` is a dict and that `gcode_handlers is ready_gcode_handlers` *before* wrapping `_USER_END_PRINT_PARK` or `AUTOXY_PRINT_FINISH_GATE`. A mismatched handler table is refused without touching those commands. This is stronger than relying on the cancellation interceptor to discover the mismatch only after native hooks have been replaced.
