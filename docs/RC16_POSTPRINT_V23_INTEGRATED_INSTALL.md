# RC16 postprint v2.3 — integrated SAVE_CONFIG-safe installer candidate

**28 December 2026: independently versioned SOURCE/CI candidate.** Printer last VERIFIED live with Klipper ready, heater_bed.control loaded, original AutoXY gate + protected handoff loaded; optional postprint absent. Recovery private receipt `20261227T122557-20d2acea373e3e95` concluded ORIGINAL_HASHES_VERIFIED and ORIGINAL_RUNTIME_VERIFIED. Owner need not restart or reinstall old versions.

## Why v2.3 is necessary

The v2.2 installer bundled the earlier `src/auto_xy_postprint_file_adapter_rc16.py` implementation which appended the postprint include AFTER any trailing Klipper generated `#*# <--- SAVE_CONFIG --->` data. That can invalidate the saved heater-bed PID `control` settings. A separate source-only fix merged as PR55, but old v2.2 is an IMMUTABLE standalone downloaded file and was not changed by the GitHub merge. The actual owner saw the missing-control Klipper shutdown; historical cause is consistent but exact failed config no longer exists. Never run the suspended PR40/v2/v2.1/v2.2 scripts.

## v2.3 integrated release boundaries

New `scripts/rc16_postprint_supervised_v23.py` rebuilds a single-file Python3.9 installer bundle from exact `main` reviewed revision `6e843f5d28dff7f460985fbf09df96eba9411bf6`, with six independently Git-blob-pinned runtime modules, INCLUDING the PR55 corrected SAVE_CONFIG-preserving source adapter. Ten approved optional postprint files remain pinned to the prior immutable reviewed release commit, with SHA validation. New include is inserted before the single exact Klipper autosave header, preserving the entire saved PID/probe offset block byte-for-byte, or appended only when the file has no SAVE_CONFIG header. Malformed trailers/duplicate includes are refused.

Normal install still checks the exact original 5 source hashes, original protected SD/resume/VAOC/print state, and requires owner acknowledgement that no other prints start during installation. An actual interactive SSH terminal and successful `sudo -v` must be present BEFORE any source backup/mutation. Real restart calls `sudo systemctl restart klipper` with terminal password prompt supported (NOT `sudo -n`), and startup acceptance requires a NEW stable Klipper service incarnation plus loaded original guards, postprint healthy native CANCEL_PRINT interposer, and NEXT OFF. New source files, config and private backups are file-hash-verified. Failures restore original files/modes and distinguish `ORIGINAL_HASHES_VERIFIED` from actual runtime readiness. Manual private-receipt rollback is independently authenticated and does not overwrite owner-edited files.

## Dedicated integrated negative tests

`tests/test_rc16_postprint_supervised_v23_integration.py` runs the *actual v2.3 embedded* installer module in disposable source directory trees using real reviewed source bytes, mock Moonraker and fake interactive sudo/systemd; it checks explicit sudo -v, passwordless/no-TTY refusals, exact `sudo systemctl restart klipper` argv, failed source/generation recovery, and for a fixture containing `#*# [heater_bed]`, `#*# control = pid`, saved Kp/Ki/Kd and probe `z_offset`, asserts the entire autosave block survives exact file install and receipt rollback unchanged. Original saved-nozzle-offset sidecar is unchanged.

CI/merge must be completed before publishing any owner download or installation command; the independent RC16 development workflow remains unsuccessfully configured and must not be claimed passing. No printer testing has occurred for v2.3. Owners remain solely responsible for preventing new print starts in the maintenance window and physically qualifying postprint nozzle movement; no exclusive software maintenance lock required.

## Owner-facing command sequence AFTER source qualification

The immutable merged release SHA will be populated after CI acceptance. **Do not run the placeholder.** First provide a read-only `check` command, then only if accepted and operator maintains no-new-prints, separately supervised `install` and `status`; if failure, inspect receipt rather than blindly retry.
