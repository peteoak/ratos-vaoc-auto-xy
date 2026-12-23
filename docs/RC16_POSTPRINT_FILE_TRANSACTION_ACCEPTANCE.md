# RC16 supervised postprint — exact-source offline filesystem transaction

**23 December 2026 | NOT A DEPLOYABLE INSTALLER.** The failed PR40 on-printer installer remains suspended. Original AutoXY was verified restored (13/13 guarded runtime checks), and no postprint module is installed. This document describes the next source-only development acceptance block.

## Restrict file scope before considering the printer

The candidate `src/auto_xy_postprint_file_adapter_rc16.py` accepts only explicitly mapped install roots (AutoXY, printer config, Klipper extras, and private backup). Its destination allowlist is limited to replacing the existing RC16 handoff and G-code prepare worker, adding their eight approved postprint modules/config files, appending exactly one include to `printer.cfg`, and creating one Klipper-extra symlink. **The existing AutoXY controller, detector, vision worker, saved offsets, cameras, commissioning artifacts, original G-code, and unrelated printer settings are not changed.**

Preflight reads all five owner-verified installed SHA256s, checks regular files and modes, verifies the candidate bytes against separately pinned SHA256 values and refuses unknown files, symlinks and any duplicate configuration include. It does not assume that GitHub code is already on the printer or that the printer is idle; those are external requirements for the future supervised installer.

Before the first source replacement, the adapter stores exact original bytes, modes and SHA256s in a private on-printer 0700 directory, writes private backup files with 0600 permissions and verifies their hashes. It keeps a separate, atomic, fsynced `phase_receipt.json` for the PR45 transaction state machine. No raw contents or credentials appear in that phase report. The actual printer's original `printer.cfg` backup is private and MUST NOT be uploaded to GitHub.

After preflight and full original-file backup, the adapter atomically installs only approved candidate files, validates exact readback hashes, and adds the configuration include LAST. It creates the known Klipper-extra link. If any later stage fails, rollback **first checks every destination** for the recorded original or candidate SHA256; it refuses to overwrite a user-modified or unknown file. It restores the original code and printer configuration, deletes only its own source files and symlink, then verifies five protected original SHA256s. The separate PR45 transaction controller persists `ORIGINAL_SOURCES_RESTORED` before a second restart, avoiding the previous misleading report of filesystem rollback failure when the service restart subsequently refused.

## Actual offline acceptance

`tests/test_rc16_postprint_file_adapter_transaction.py` constructs the five canonical original RC16 sources from the authoritative GitHub repository inside a disposable tempdir, creates private representative printer configuration and offsets outside the approved targets, and instantiates the source-restricted adapter with the exact candidate payload. Tests cover:

- Full preflight and backup with no modification to printer sources, preserved source mode and private 0600/0700 backup permissions.
- Normal file installation and exact rollback, including the printer include and symlink.
- Injected partial source replacement, failed first and second Klipper restart, failed new runtime readiness and independently durable source-vs-service receipts using the real PR45 transaction runner and fake service operations.
- Rejecting changed original source hash, unexpected addon file or symlink, change after backup, unknown/owner-modified file before rollback, arbitrary destination aliases and privacy-sensitive receipt contents.

This is **offline simulated service readiness and actual temporary-file I/O**, not an installed or physically tested AutoXY release.

## Remaining release requirements

The future installer still needs a source-pinned immutable payload download and inspection, active read-only printer idle/fault/virtual-SD/handoff checks, proven noninteractive service start capability, strict runtime `ready_phase=HANDLERS_ARMED` and native CANCEL_PRINT guard verification, bounded restart rollback, and exact owner receipt-based recovery. Only a new, independently reviewed versioned release—not the old PR40 installer—may connect these filesystem operations to live printer service actions. Physical postprint camera/nozzle motion will still require the owner-supervised trial and clearance decision.
