# RC16 supervised post-print beta — immutable source and runtime release gates

**23 December 2026 — offline development only. NOT AN INSTALLER. DO NOT run the failed PR40 installer.** The owner confirmed complete restoration of original protected RC16 source and 13/13 live safeguards. No post-print addon is installed, and the original print workflow remains available.

## New acceptance layers

`src/auto_xy_postprint_pinned_sources_rc16.py` pins **exactly ten** reviewed post-print candidate source files by immutable `d6dad9f5858a8aa5e8b09a95ffbf5079a670621b` GitHub commit and exact Git blob SHA1. The stage requires an exact filename set and real bytes for every approved destination; one changed byte, unexpected file, missing file or mutable branch is refused. This stage is a pure validator; it does not fetch files or install anything. Its source hash results feed PR47's private-file transaction adapter. Git blob SHA1 is an integrity pin for source identity, not a cryptographic signature or user identity.

`src/auto_xy_postprint_release_gate_rc16.py` validates complete **active** Moonraker and Klipper snapshots, never mere service state. Before installation the original gate, handoff and native END_PRINT must be loaded, Klipper ready, no paused/printing/virtual-SD/native VAOC activity, no persisted AutoXY fault and no occupied protected handoff. The original SD API and resume API must both be guarded, and there must be no partially installed post-print addon/config/macros. Missing and unknown fields fail closed.

After a successful restart, the candidate addon must report `enabled=true`, `hook_installed=true`, `ready_phase=HANDLERS_ARMED`, `cancel_entry_guard_healthy=true`, original protected SD/resume guards armed, operator macros present, and **NEXT OFF, no active post-print session, no owner ACK**. This independently validates PR46's two possible Klipper-ready callback orders. Neither the addon status nor a successful source copy constitutes physical nozzle/camera testing or print authorization.

On failed installation, PR47 independently proves original source SHA256 restoration, then a second Klipper restart must pass the original runtime gate. Source restoration and service restart remain separate states as in PR45. All returned results explicitly mark `printer_print_authorized=false` and `postprint_motion_authorized=false`.

`src/auto_xy_postprint_release_coordinator_rc16.py` composes those three pure layers with PR45's source-vs-runtime transaction state machine and PR47's actual private temp-file adapter. It accepts only **injected** read-only status, explicit restart permission and a synthetic service action for offline tests; no Python module in this composition can reach Moonraker, run sudo, contact a camera, send G-code or modify the owner's printer.

## Critical pre-write safety discovery

An original print could start while a release installer was busy making its private file backup. A single idle check at the beginning is NOT sufficient. If the old transaction checked idle inside the source-apply callback and saw a newly printing machine, its generic recovery branch could erroneously attempt a Klipper restart while that print was active. The pure PR45 runner therefore now supports a **second read-only `before_apply` gate after the complete private backup, but before ANY source write**. A failed preapply gate persists `PREAPPLY_REFUSED` with `source_state=UNMODIFIED_BY_THIS_TRANSACTION` and performs **zero** source writes and **zero** restart/rollback service actions. A false or unavailable non-interactive service restart permission check also blocks before backup.

**This second snapshot still does not solve the race between the final status read and first source write.** A future live installer MUST establish an exclusive, demonstrable maintenance/print-start exclusion boundary before any source mutation, and retain it through restart and runtime validation. Until that exists and is independently tested, this candidate is expressly NOT INSTALLABLE on the printer. It must never be distributed as the new live beta installer or described as physical validation.

## Offline acceptance evidence

`tests/test_rc16_postprint_pinned_source_stage.py` uses real authoritative repository bytes to validate the 10 immutable Git blobs; `tests/test_rc16_postprint_runtime_release_gate.py` tests missing/stale, print/VAOC/SD busy, unknown offsets/fault flags, original guard loss, cancellation failure, partial readiness, unexpected NEXT arm and post-print macro omissions. `tests/test_rc16_postprint_release_coordinator.py` executes real PR47 file I/O on disposable temporary source trees and PR45 durable state handling against fake Moonraker/daemon statuses. Scenarios include no-op read-only preflight, safe one-shot default OFF activation, source hash mismatch, restart permission denial, a newly active print after backup, missing cancellation hook, first/both restart failures, and truthful original-source recovery with runtime still unverified.

Existing safeguards remain: original printer motors disable at print end; fresh dual-tool print requires independent fresh homing, heatsoak and camera alignment; copy/mirror/single-tool bypass AutoXY; original protected two-tool print must not be released on a stale token. Post-print remains manually opted in **for exactly the next eligible print only**, with owner-responsible finished-part travel clearance, no post-print offset correction and no assumptions from offline tests.

## Next release gates

1. Develop and test exclusive print-start maintenance protection for the entire source replacement/restart window without unprotected SD/M24/resume paths.
2. Construct NEW versioned standalone CLI from pinned sources, with read-only check, complete phase receipts, bounded restart/verification, and exact receipt rollback. Keep suspended PR40 CLI unchanged on the printer.
3. Re-run complete offline CI and a faithful Klipper RatOS startup/command ownership test, then provide pinned download, installation, physical supervised trial and rollback commands.
4. Owner physically validates post-print camera path and printed nozzle alignment result; offline tests are not hardware qualification.
