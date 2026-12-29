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

## PR #59 merged — qualified offline release, owner-supervised printer installation

PR #59 merged at immutable main Git SHA `4e4311a557874de9c95a47732ce6b3a9f822be5a`; importantly, this is a true merge, so the separately source-pinned candidate commit referenced inside the installer remains reachable from main. The reviewed PR head `0ba820e62356cbfd87658d59e83ef70d32e362a6` passed **1020 automated tests run, 5 skipped, zero failures** (AutoXY RC15 dev5 offline review run 52434163662, job 162200904688). The separate historical RC16-development.yml workflow remains failing and is not represented as passing. No physical printer test has been done for this release.

Exact reviewed Python installer blob: `5d7ae93438cde7118f2ddfdbb7cbccb838baa58e`. New runtime and sealer pinned blobs: `8fc21568fa599a4191d5c549e4562c046298ac69`, `b24ff8ffe6331eb31cb8c8779c895991efd9c6e6`.

### 1. Confirm idle, then download + READ-ONLY preflight

With the owner observing the printer, ensure the prior failed print has properly stopped and both hotend/bed heater targets are off. If there is still an active or selected print, use normal supervised Mainsail Cancel Print. Do not issue M24/direct virtual-SD/END_PRINT or arbitrary original completion token. Mainsail `AUTO_XY_POSTPRINT_NEXT_OFF` should be run to clear any prior experimental opt-in. If an AutoXY fault remains, follow the original guarded recovery; do not silently clear flags.

```bash
REV=4e4311a557874de9c95a47732ce6b3a9f822be5a
mkdir -p /home/pi/AutoXY_Diagnostics
curl -fL --retry 3 \
  "https://raw.githubusercontent.com/peteoak/ratos-vaoc-auto-xy/$REV/scripts/rc16_postprint_inline_upgrade.py" \
  -o /home/pi/AutoXY_Diagnostics/rc16_postprint_inline_upgrade.py
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_inline_upgrade.py check
```

Expected `READY_FOR_SUPERVISED_INLINE_UPGRADE`, `ORIGINAL_V23_RUNTIME_IDLE_PROTECTED`, files=2, and changes_made=false. No sudo password prompt, new source, backup, Klipper restart, G-code or movement during this preflight. If it refuses, STOP. Do not assume v2.3 code source still matches if the owner has since changed or installed another patch; preserve the diagnostic result.

### 2. One owner-supervised installation command (only if check PASSES)

Owner keeps printer physically idle with no other new print starts throughout installation and rollback. Interactive SSH console required for normal sudo password prompt.

```bash
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_inline_upgrade.py install \
  --ack-idle-maintenance-window
```

Expected `NEW_RUNTIME_VERIFIED` and an exact new PRIVATE `inline-two-files-.../receipt.json` path. The installer authenticates `sudo -v` before modifying any code and uses the owner-established `sudo systemctl restart klipper` to load new Klipper addon. The original protected handoff and factory RatOS macros are not changed. The old M73 worker sealer is backed up and replaced with inline sealer. This is a supervised beta, and source/runtime verification is not a physical nozzle/finished-part clearance test.

### 3. Read-only post-install status

```bash
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_inline_upgrade.py status
```

Expected `INLINE_UPGRADE_ALREADY_PRESENT`, `INLINE_RUNTIME_IDLE_PROTECTED`, loaded original SD/resume/cancel guards, `heater_bed.control`, and OFF NEXT opt-in. Do not start a print if any gate is refused or Klipper shows an error.

### 4. Rollback only if required after receipt review

Do NOT blindly retry install on a refusal: an original-source restore may have already succeeded. The installer emits a private receipt if it reached file modification; check the reported state and only use that exact receipt when manual rollback is necessary and printer physically idle.

```bash
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_inline_upgrade.py rollback \
  --ack-idle-maintenance-window \
  --receipt /home/pi/AutoXY_Postprint_RC16_Backups/inline-two-files-ACTUAL/receipt.json
```

Replace `inline-two-files-ACTUAL` with the real private directory printed by the install. `--ack-offline-recovery` is only for independently owner-confirmed physically idle Klipper-unavailable recovery, never to override a known active/selected SD or VAOC job. A successful rollback restores only the original optional addon and PR57 worker, maintaining original printing. It verifies new service generation and old guarded runtime. Owner's nozzle offsets and printer.cfg remain unmodified.

### 5. First actual camera/print acceptance (separate from installation)

Only if loaded runtime checks pass, choose one short, low-profile independent T0/T1 print with owner-verified safe path to fixed VAOC camera. Arm using existing Mainsail `AUTO_XY_POSTPRINT_NEXT_ON` (macro contains ACK=1), then start ORIGINAL slicer file through normal RatOS. Expected generated G-code has signed inline measurement immediately before unmodified END_PRINT and M73 after. Normal RC16 six-gate start remains mandatory. Supervise and report measured drift/status before print complete; camera function still physically unverified. No new offsets are applied.
## 29 December 2026 — owner source-identification confirms PR58 addon was installed

The user executed a read-only Git blob scan after the initial inline upgrade refused `UNKNOWN_OWNER_EDITED_INSTALLED_SOURCE`. Actual on-Pi blobs are: `klipper/auto_xy_ratos_handoff_rc16.py` = `71cc8cea1655fa0c76c3a32f929519067352f914` (exact PR58 handoff, 42919 bytes); `klipper/auto_xy_postprint_rc16.py` = `d82cea1b3d8f1273a728b8089bb25298563a5b95` (exact PR58 addon, 29984 bytes); `workers/rc16_postprint_terminal_lab.py` = `bff64e494cf4380bb482f1fe8178986775a12289` (exact PR57 M73 worker, 12473 bytes). There is NO unknown edited source. Initial installer incorrectly recognised ONLY v2.3's addon SHA `5d53d135...` while it correctly recognised PR58 handoff and the PR57 worker.

PR inline installer patch branch `fix/rc16-inline-pr58-installed-addon-20261229` adds *one* exact known PR58 addon Git blob to the allowed SOURCE startup set, not wildcarded owner edits. It retains the existing exact handoff variant checks, original protected AutoXY gate, and candidate addon/worker source SHA pinning. The private original receipt now records `original_blob` per file, verified against the EXACT backed-up file and one of the reviewed original variants. Both an ordinary explicit rollback and automatic failed-restart recovery restore the ACTUAL installed PR58 addon (rather than substituting v2.3), preserving file modes and untouched original handoff, saved nozzle offsets and printer.cfg. Any source not in this reviewed set still refuses before private writes. New actual source triplet tests exercise read-only preflight and exact full upgrade/restore, failed Klipper restart and tampered backup/owner edit refusals. These are offline, do not claim printer testing.

Initial user's pasted `curl` error 404 was only because terminal pasted a bracketed-paste `^[[200~REV=...` prefix so the shell did not set REV; subsequent exact SHA download succeeded with 20254 bytes. Only the second command's read-only `check` was executed and refused. This is NOT proof of an attempted source installation. Do not advise chmod, direct editing, manual backups, bypassing exact source pins, or reusing an installer that rejects the user's known reviewed PR58 addon.

Wait for CI and a reviewed immutable merged replacement installer before new check/install commands. Avoid installing while an active/selected virtual SD file or heater targets remain after the earlier failed wrapper. Operator retains physical no-new-print responsibility.
## 29 December 2026 — PR #60 MERGED: owner site-source mismatch solved, no on-printer changes

User's last READ-ONLY command conclusively identifies the on-printer triplet as `handoff 71cc8cea1655fa0c76c3a32f929519067352f914` (PR58), `postprint addon d82cea1b3d8f1273a728b8089bb25298563a5b95` (PR58), and worker `bff64e494cf4380bb482f1fe8178986775a12289` (PR57). The first PR59 installer `check` failed because its addon startup allowlist omitted the exact known PR58 addon SHA; NOT an unknown owner edit. PR #60 merged with a TRUE MERGE at immutable Git revision `389e5c6b5a68999c91379879d60b5dc982caf435`, reviewed head `8418219cfd8abdfbdfb604f36790571f4b7045dc`. Updated one-file script `scripts/rc16_postprint_inline_upgrade.py` Git blob `914aaaab4f8546d41530206967236e024597979c` now recognises the exact PR58 addon as an APPROVED starting source while still rejecting any other/owner-edited bytes. Original file SHA is recorded privately per destination and explicit rollback AND failed-install recovery restore EXACT previous PR58 bytes/mode, not the v2.3 variant by assumption. Original handoff, native RatOS END_PRINT, PR57 worker before opt-in source upgrade, saved XY/Z nozzle offsets and printer.cfg untouched.

New offline tests include authentic PR58 handoff/addon + PR57 worker read-only gate, exact candidate install and private receipt PR58 restore, failed service-restart rollback preserving PR58 byte-for-byte, private backup corruption/unknown owner-edit refusal. **1024 Python tests executed, 5 skipped, zero failures** in GitHub AutoXY RC15 dev5 offline review workflow run 52454017955, job 162266734803 (HEAD of reviewed PR). Separate historical RC16 development workflow unsuccessful and not claimed passing. No physical printer verification of PR60 changes; user needs download/recheck.

Owner-facing READ-ONLY first command (avoids shell REV variable and accidental bracketed-paste prefix):

```bash
curl -fL --retry 3 \
  https://raw.githubusercontent.com/peteoak/ratos-vaoc-auto-xy/389e5c6b5a68999c91379879d60b5dc982caf435/scripts/rc16_postprint_inline_upgrade.py \
  -o /home/pi/AutoXY_Diagnostics/rc16_postprint_inline_upgrade.py
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_inline_upgrade.py check
```

Expected `READY_FOR_SUPERVISED_INLINE_UPGRADE` IF current printer Klipper READY, protected handoff idle, postprint NEXT OFF, virtual SD has NO selected file, native VAOC idle and no persisted fault, heater_bed.control loaded. A refusal on one of these live runtime checks is important: do not bypass, source edit or proceed. If preflight passes and owner ensures no new prints during maintenance, one `install --ack-idle-maintenance-window` SSH command invokes interactive sudo and restarts Klipper, then read-only `status` must report `INLINE_UPGRADE_ALREADY_PRESENT`, `INLINE_RUNTIME_IDLE_PROTECTED`. Private backup receipt for exact original PR58 addon+PR57 worker. No owner printer changes via these GitHub actions.
