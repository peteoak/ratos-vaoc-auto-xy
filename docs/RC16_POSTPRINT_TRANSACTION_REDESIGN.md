# RC16 post-print beta — source-only installer reliability engineering

**23 December 2026. NOT A LIVE INSTALLER; no Pi files changed.**

## Actual printer evidence and remaining uncertainty

User's latest owner-run, read-only PR44 log audit inspected six Klipper files but every one returned `SCANNED_PARTIAL` due a 12-second per-file limit. Four files had 1, 1, 2 and 1 `traceback_marker` matches; file index 6 had three traceback markers and seven `klipper_service_error` matches; file index 1 had no categories. These categories have **not been assigned to the actual December 22 22:37 installation** and may have happened at other times. No observed `postprint_addon`/`postprint_worker` references in the processed segments. The diagnostic itself reported `cause_of_2026_12_22_install_error_still_unproven: true`. No additional raw log upload or repeated printer interrogation is needed; handle cause as UNKNOWN until a new instrumentation strategy can distinguish failure phases.

Owner's independent evidence still proves `ORIGINALS_RESTORED` (exact original handoff/worker/printer.cfg hashes, no new addon/cfg/symlink, all original backups valid) and **13/13 active Moonraker RC16 protections passed** (Klipper ready, guarded SD+resume, VAOC inactive, no fault). Ordinary original printer use may resume; postprint is NOT installed and the old PR40 installer must not be run.

## Explicit source-vs-service failure separation

New source-only `src/auto_xy_postprint_install_transaction_rc16.py` defines a dependency-injected transaction orchestrator that executes ordered, auditable operations while never accessing the printer directly. A future installer supplies source-pinned/idle-preflight callbacks, durable backup + receipt, apply, restart, active protected-handoff readiness check, source restore, SHA validation and original-runtime readiness check. The orchestrator itself has no sudo, network, camera, filesystem writes or G-code.

**Key contract:** source restoration is persisted as `ORIGINAL_SOURCES_RESTORED` *before* any attempt at an original Klipper restart; a later service command failure must be labeled `ORIGINAL_RUNTIME_NOT_VERIFIED` with `source_state=ORIGINAL_HASHES_VERIFIED`, **not** an alleged failed filesystem rollback. Original hash failure is `ORIGINAL_SOURCE_RESTORE_UNVERIFIED`; rollback operation error is `SOURCE_RESTORE_FAILED`. Preflight and backup/receipt failures abort before modifying sources. Reasons are exception types only, with no embedded private log content, filesystem paths or printer credentials.

`tests/test_rc16_postprint_install_transaction.py` provides injected happy-path and independent failures for precheck, backup, atomic receipt, partial source write, first Klipper restart, readiness validation, original source restore, SHA recheck, second restart, original runtime verification and private receipt failure. Every returned status includes `printer_print_authorized=false` and `postprint_motion_authorized=false` because successful installation is not permission to move a nozzle or release a protected print. This source-only suite is designed to reproduce the earlier misleading error and prevent it recurring without deliberately breaking the owner's working printer.

## Remaining production release blockers

1. Build and separately audit the exact-source installation adapter; do not connect a disabled historical installer to this orchestrator by accidental side effect.
2. Demonstrate true Klipper/RatOS G-code command ownership and event callback order under a faithful runtime mock and reject collision/handoff registration problems BEFORE applying file replacements.
3. Enforce checksum-based restore and service readiness checks, durable receipts and precise non-sensitive failure phases; preserve original private installer backup.
4. Address remaining runtime one-shot source/terminal, motor/thermal and camera sampling integration issues with test coverage; no fake acceptance that bypasses actual session proof.
5. Only then produce a new immutable source-pinned installer and supervised initial printer check with full rollback commands. Never equate CI with real printer verification.
