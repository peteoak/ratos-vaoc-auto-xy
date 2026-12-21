# RC16 — authenticated success-end G-code, cancellation-sensitive postprint origin (offline prototype)

**22 December 2026. Status: source-only experimental validation. No printer installation or camera movement.**

## Why a generic END_PRINT hook alone is unsafe

The owner's RatOS 2.1 END_PRINT and CANCEL_PRINT are both loaded. CANCEL_PRINT invokes END_PRINT BEFORE CANCEL_PRINT_BASE, therefore a post-print camera measurement cannot rely on merely entering `_USER_END_PRINT_PARK`, on print_stats still being `printing`, or on a single earlier marker. A print may be cancelled while its final G-code is being read. A moving camera verification could then run on a cancelled or interrupted print.

## Source-bound success terminal

New pure file worker: `src/tools/rc16_postprint_terminal_lab.py`. When and ONLY when a new protected independent two-tool print is the one the owner opted into, and the original generated G-code has passed the normal RC16 prepare/verify gates, it can atomically replace the one **last executable** `END_PRINT` in the private generated file with `AUTOXY_POSTPRINT_SUCCESS_END TOKEN=<random 64 hex nonce>`. It never modifies the original owner's G-code or other files. It refuses incomplete RatOS metadata, source symlinks, unsupported G-code/earlier print-end commands, duplicate/incorrectly ordered six protected-gate macros, duplicate final END_PRINT or any already embedded postprint or cancel command. It produces the final byte SHA256, inode/timestamp fingerprint, exact file name and private one-shot nonce; all must be checked again before handing the generated file to virtual SD. A separate proof function detects file edits after sealing. New tests cover these failure conditions and source integrity.

An operator cancellation executes normal RatOS `END_PRINT` through the CANCEL_PRINT macro, and never the generated-file private success terminal. New pure Klipper-boundary model `src/auto_xy_postprint_end_origin_rc16_lab.py` binds a verified file identity and nonce to the current, freshly calibrated protected session. `AUTOXY_POSTPRINT_SUCCESS_END` must invoke native END_PRINT **exactly once regardless of any postprint error**. While this native call is actively running, a future `_USER_END_PRINT_PARK` hook can inspect that known success origin; after return it is cleared and cannot be reused. An ordinary CANCEL_PRINT call creates no success scope.

**Cancellation during the successful END_PRINT is a remaining integration risk.** If the operator cancels while a cooling or camera capture procedure yields Klipper's reactor, the cancellation can enter END_PRINT while the success scope is open. Therefore the source model still requires an authenticated **cancel-entry invalidation signal** before allowing any postprint movement. A future implementation must interpose on the real `CANCEL_PRINT` entry or otherwise prove non-interleaving. It MUST refuse hardware movement if this signal is missing or cannot be trusted. The current lab `hook_readonly()` always reports `hardware_motion_authorized=false`, even if source origin is good. The owner may supervise physical clearance but cannot disable this software cancellation guard.

## What must be implemented to make this installable

1. Versioned coordinator/worker upgrade, producing the sealed output and binding exact generated G-code digest and terminal nonce to RAM-only one-print arming; never seal single-tool/COPY/MIRROR or an unverified protected file. Ensure the exact six protected start macros remain intact.
2. A new Klipper `AUTOXY_POSTPRINT_SUCCESS_END` command that calls native `END_PRINT` in a `finally` block and never skips native motor/heater/parking sequence, plus safe `_USER_END_PRINT_PARK` hook composition. Existing RatOS user hook is currently empty, but that is a site observation—not permission to replace future custom hooks.
3. Verified entry-level cancellation invalidation BEFORE RatOS's native CANCEL_PRINT calls END_PRINT. Do not simply examine print_stats after cancellation. This must work on all supported Moonraker/UI cancellation flows.
4. Post-print camera adapter: capture T0/T1/T0 twice with original physical VAOC motion and commissioned pixel-to-mm matrix and four unique source photos; no saving offsets or correcting nozzle alignment. Enforce same print homing/motors/temperature/offset reference and bounded cooldown and snapshot deadlines.
5. Exact-source checks, rollback, safe supervised owner consent for ONE eligible print, and physical printer verification. The owner takes responsibility for finished-part route selection but does not waive software safety interlocks.

Do NOT supply a live installer for these source-only modules yet. See `docs/RC16_POSTPRINT_XY_DIAGNOSTICS.md` and current development handover.
