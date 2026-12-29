# RC16 Postprint redesign — owner-selected G-code command before original END_PRINT

**29 December 2026 | architecture decision and offline source validation. NO new on-printer release is installed by this design.**

## Decision

The user explicitly directs us to **revert/retire the experimental postprint completion-wrapper architecture** and adopt a simpler optional command inserted into a generated RatOS-processed two-tool G-code file **before its original `END_PRINT`**, with no change to the production RC16 protected preprint calibration workflow.

The current on-printer state as last confirmed: v2.3 experimental postprint extension loaded and PR57 M73 worker-only fix installed. The owner has NOT confirmed installation of PR58 SD-open reset patch, and no actual successful postprint alignment/camera measurement has occurred. Error sequence:

1. Earlier file worker refused Orca trailing `M73` and had Python worker circular import. PR57 owner confirmed applied.
2. Afterwards `Untrusted/stale postprint success token` from substituted terminal wrapper.
3. Later, at 10:38, twice: `AutoXY postprint start binding failed; print not authorized: One-print optical diagnostic was not armed at verified print start`. The old addon binds through a *replacement* `AUTOXY_PRINT_FINISH_GATE` handler and uses `PostPrintSession.begin` after physical homing. Its event handler calls `session.abandon` on normal homing/motor events, so owner NEXT may be lost before finish.
4. Because a failed wrapper can prevent normal `END_PRINT`, confirm current physical printer and heater state before any new printer actions. NEVER insert a copied nonce, `M24`, direct SD bypass, manual `END_PRINT`, or another print until original safe idle state is proven.

## Intended final G-code

Only if the operator has armed a SINGLE eligible independent T0/T1 print and the original protected six-command AutoXY preparation verifies:

```gcode
; ... original protected start and printing G-code ...
AUTOXY_POSTPRINT_MEASURE TOKEN=<fresh, unguessable, per-generated-file nonce>
END_PRINT
; original comments remain
M73 P100
```

The final M73 is preserved verbatim after END_PRINT, not relocated. The existing RatOS `END_PRINT` body, original user file, unrelated prints and protected T0/T1 calibration remain untouched. The command is inserted ONLY into a still-unselected, generated protected file after original six-gate verification and before that file's registry SHA + fingerprint are finalized. Before accepting the prepared file, RC16 compares one complete SHA256 and a complete file fingerprint; any mismatched registry/source/digest refuses print.

## Runtime state model (implementation acceptance gates)

1. **OFF**: default on Klipper startup. `AUTO_XY_POSTPRINT_NEXT_ON ACK=1` is operator command; opt-in never persists in SAVE_VARIABLE.
2. **ARMED**: owner acknowledges physical finish-part clearance for the NEXT eligible independent T0/T1 print, not single-tool/COPY/MIRROR. Repeated ON, armed on active job, pending faults or inconsistent SD state refused. NEXT_OFF disarms immediately.
3. **RESERVED**: trust coordinator consumes NEXT and records exact generated filename, sha256, nonce, fingerprint and owner consent before one native SD file selection. Normal pre-print homing, heatsoak, successful VAOC, tool selection and the final preprint finish gate **DO NOT CANCEL** this reservation. A physical rehome or motor-off **after** calibration invalidates the diagnostic, not the normal print or END_PRINT.
4. **PRINTING**: no special finish gate interception and no replacement global RatOS END_PRINT/CANCEL_PRINT handler. Normal RC16 protected print start remains mandatory. A refused calibration blocks printing as it did before postprint feature. Cancel/virtual SD file swap/operator OFF invalidates diagnostic.
5. **INLINE_CALLED**: only the signed command from that exact registered active virtual-SD file, with protected original gate `FINISHING`, fresh same-print calibration report, exact unchanged offsets/motor state, file SHA, filename, near-terminal file position, one-use nonce, owner clearance, temperature and VAOC checks may start a read-only diagnostic. Reject console replay, wrong file, tampered token or a second invocation. Unqualified diagnostic **returns NOT_RUN**, never assumes alignment passed.
6. **MEASURE_ONLY**: postprint optics/VAOC movement must remain separately physically approved, never adjust offsets or perform automatic retries. Sensor/camera image files governed by existing retention. Two readings, repeatability, pre-to-post delta and PASS/DRIFT/UNSTABLE/NOT_RUN posted before original END_PRINT. The entire process must be bounded in time. When cooling required, turn heaters off inside the optional command BEFORE waiting or moving; do not restore heater targets. Camera motion must only start when the printer's actual safe travel/clearance prerequisites and temperature bands are satisfied. Diagnostic cancellations/emergency stops must stop future movement, not override safety protection.
7. **END_PRINT**: ordinary RatOS command executes from the original file regardless of expected diagnostic refusal. If optional motion actually fails, the diagnostic attempts safe native VAOC exit and prints a NOT_RUN status. Expected fault must be caught and logged without raising a G-code error that prevents original END_PRINT; hardware shutdown/emergency errors cannot be guaranteed recoverable. Do not create a second completion command or intercept RatOS END_PRINT.
8. **DISARMED**: after completion/cancel/error/restart, NEXT and selected job reservation are cleared. The NEXT flag must not be consumed by routine preprint homing (previous live defect).

## Source implementation staged in this branch

- `src/tools/rc16_postprint_inline_rc16.py` is a pure, source-only transformation: before the untouched END_PRINT, inject one nonce-tagged `AUTOXY_POSTPRINT_MEASURE`. It rejects duplicate END_PRINT/unsafe terminal motion/extra protected gates/untrusted postprint commands, preserves every original generated file byte and optional bounded trailing Orca M73, rewrites only an unselected generated stage atomically and returns a fresh SHA/fingerprint. It cannot move a printer or authorize a print.
- `tests/test_rc16_postprint_inline_terminal.py` exercises real temporary generated stage data, original END_PRINT+M73 preservation, unique inline command, no-file change on refusal, output SHA/fingerprint, opt-in and token tamper/duplicate refusal.

**This PR is NOT a live release.** To fully qualify the redesign, build a new small Klipper addon that registers *only* the operator opt-in/status and inline measurement commands (no finish gate substitution, no custom end wrapper and no native macro body mutations), a matching worker/coordinator that uses the inline sealer after the protected original prepare process, plus state-machine tests for homing, cancelling, SD swaps, hotend cooling, camera failure and unconditional expected-failure return to native END_PRINT.

## Single-install simplicity / source recovery design

Prefer **one immutable pinned download** containing `check`, `install`, `status`, `rollback` subcommands, rather than rounds of ad hoc patches. A single transactional upgrade should preserve the established v2.3 protected print gate/RetOS source and all offsets, replace only needed optional addon + handoff + worker-module sources, retain original config with existing `SAVE_CONFIG` block byte-for-byte, remove the legacy wrapper from generated output, and pass actual disposable filesystem and fake Klipper integration tests BEFORE owner install. The installer must recognize only exact installed v2.3 / known PR57 patched worker Git blob variants, preserve private 0700/0600 backup and rollback receipts, reject unknown owner edits/active prints/SD selections/VAOC/fault states, use the owner's interactive `sudo -v` and `sudo systemctl restart klipper` if Klipper Python source changes, and verify a NEW stable service generation and live SD/resume/AutoXY protection after restart. One SSH command for `check`, one `install`, one `status`, one `rollback` only if needed. Owner remains responsible for no print starting during installation window.

## Required offline acceptance before delivering installation

- Static Python 3.9 syntax and exact source hashes; verify startup command ownership.
- Existing independent-two-tool protected start, six commands, fresh homing and 2x XY proof unaffected; single-tool/COPY/MIRROR not opted into postprint.
- Generated print: end command appears once and immediately before original END_PRINT; RatOS footer M73 preserved in place; file SHA and native print-start registration pass.
- No operator ON: generated file and original END_PRINT untouched.
- Armed but normal pre-print home / heatsoak / calibration: reservation survives.
- Real cancellation, SD reset after open, print change, manual OFF, unexpected post-calibration motor-off/rehome: movement disarmed; ordinary END_PRINT still executes on successful job.
- Inline command spoof/replay, stale file, wrong nonce, duplicate, changed file hash, wrong position or a raw console command: no camera motion.
- Expected cooling timeout, camera failure, VAOC refusal and unstable readings: NOT_RUN status, return to existing END_PRINT and motors-off (unless Klipper itself aborted).
- Backup rollback from a partly replaced addon/worker, private receipt validation, owner-edited config/source refusal, successful new service generation, post-start SD/resume guards.
- CI full offline test suite pass AND actual owner-supervised physical camera/finished-part clearance afterwards. **Never claim physical test before owner confirms.**

Until the entire integrated replacement is reviewed and offline-qualified, leave the installed experimental postprint OFF; do not use PR58 SD-open token patch as a substitute for this architectural simplification.
