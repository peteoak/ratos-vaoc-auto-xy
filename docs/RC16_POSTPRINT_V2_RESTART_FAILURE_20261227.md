# RC16 post-print v2 failed-install: exact 27 December restart-stage evidence

**27 December 2026. NO NEW INSTALL OR RESTART IS AUTHORIZED by this document.**

The owner ran the source-pinned v2 installer after a verified `READY_FOR_OPERATOR_SUPERVISED_INSTALL` preflight. Installation reported `ORIGINAL_RUNTIME_NOT_VERIFIED`, `source_state=ORIGINAL_HASHES_VERIFIED`, `reason_code=InstallerRefused` and private receipt:

`/home/pi/AutoXY_Postprint_RC16_Backups/20261227T060007-f11569b2915c88d6/phase_receipt.json`.

An independent, subsequent `status` call reported `ORIGINAL_RC16_IDLE_READY`, `postprint_installed=false`. The original protected runtime is presently reporting ready, but that status is not fresh physical print testing. Do NOT retry v2.

## Definite deduction from private receipt order

The owner provided this exact phase order:

1. `READ_ONLY_PREFLIGHT_PASS`, `BACKUP_COMPLETE`, `SOURCE_INSTALL_IN_PROGRESS`.
2. `SOURCES_INSTALLED` (the new candidate files passed SHA readback).
3. `SERVICE_START_REQUESTED`.
4. `INSTALL_FAILED` immediately — **no `VERIFY_NEW_RUNTIME`**.
5. `RESTORE_ORIGINAL_SOURCES_IN_PROGRESS`, `ORIGINAL_SOURCES_RESTORED` (`ORIGINAL_HASHES_VERIFIED`).
6. `ORIGINAL_SERVICE_RESTART_REQUESTED`.
7. `ORIGINAL_RUNTIME_NOT_VERIFIED` immediately — **no `ORIGINAL_RUNTIME_CHECK_REQUESTED`**.

In the reviewed PR45/PR50 transaction implementation, those two missing phase markers can occur only when the `restart_klipper()` callback raises before returning normally (assuming the receipt is genuine, as owner inspected). In particular, **neither failed attempt reached its post-restart runtime gate.** The problem therefore must not be inaccurately described as a failed camera/nozzle measurement, missing CANCEL_PRINT guard, or the postprint READY phase failing acceptance.

The v2 restart callback runs `sudo -n <resolved-systemctl> restart klipper` with 45-second timeout and captures stdout/stderr privately but throws only a class `InstallerRefused`. Its transaction receipt discarded the command-specific safe error code. Thus we cannot distinguish a nonzero service process exit, a 45s timeout, or an underlying subprocess error from the provided receipt. A previous successful `sudo -n -l ... restart klipper` **policy query** does not prove the actual restart command completed successfully. An original runtime becoming ready later is consistent with that uncertainty.

## Engineering correction, source-only

`src/auto_xy_postprint_install_transaction_rc16.py` now preserves only strictly allowlisted `KLIPPER_RESTART_NONZERO_EXIT_<integer>`, `KLIPPER_RESTART_TIMEOUT`, `KLIPPER_RESTART_OSERROR`, `KLIPPER_RESTART_COMMAND_MISSING` or `KLIPPER_RESTART_SUBPROCESS_FAILURE` codes in future private phase records; all other exception contents remain type-only to avoid private data leaks. The already-installed, immutable v2 installer bundles older backend source and **does not automatically receive this correction**.

A new **read-only** `scripts/rc16_postprint_v2_restart_stage_readonly.py` can confirm the witnessed phase markers, inspect *current* Klipper service unit status and exact noninteractive sudo policy, and count only coarse `klipper.service` journal event categories in a narrowly dated `2026-12-27 05:55–06:30` Pi-local window. It runs **no restart**, no G-code, no printer writes and never prints raw private journal lines or backed-up source contents. Historical journal keyword matches can be informative but **cannot reconstruct an exception subtype that v2 discarded**. This tool is not an installation, rollback or hardware test.

## Operator state and next action

Original source bytes were proven restored in the private receipt, and the owner subsequently confirmed `ORIGINAL_RC16_IDLE_READY` with postprint absent. **No additional manual rollback is required solely by this evidence**. Normal printing still requires the original protected per-job preflight and VAOC restrictions. User retains responsibility for no new prints during any future install/rollback; an exclusive software lock is not demanded.

Do not rerun either historical PR40 or failed v2 installer. Determine the actual restart failure class, then build/test a corrected independently pinned installer with safe restart diagnostics and bounded recovery, obtaining owner-supervised physical printer validation only after the source and CI gates pass.
