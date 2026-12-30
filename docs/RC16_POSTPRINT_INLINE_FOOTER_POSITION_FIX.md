# AutoXY RC16 — footer-aware inline terminal verification

## 30 December 2026 | owner hardware evidence

The operator performed a read-only source audit of the latest protected inline print. Exact observed data: file size **102,899 bytes**; exactly **one** `AUTOXY_POSTPRINT_MEASURE TOKEN=...` marker; **67,377 bytes after the marker line**, and an original `END_PRINT` in the suffix. Mainsail at 18:58 showed `AutoXY postprint NOT RUN: Not executing protected file terminal section. Continuing ORIGINAL RatOS END_PRINT.` This proves that the expected diagnostic failure was reported WITHOUT suppressing the normal RatOS end macro, but does NOT prove any postprint camera movement or XY result. The owner had previously run PR60 inline upgrade, although we have no fresh status/installer receipt in this turn. Do not claim newly developed code installed on the printer.

The installed inline optional addon `src/auto_xy_postprint_inline_runtime_rc16.py` rejected a diagnostic unless `file_size-file_position<=2048`. This compares progress with **the end of the whole file**, not the last executable G-code. The strict generated-file preparer allows arbitrary-length **comment-only postprocessor metadata after END_PRINT** plus at most one bounded terminal `M73` progress report. Consequently a valid signed inline command just before END_PRINT may be tens of kilobytes away from EOF while still being the final diagnostic executable instruction. The owner's file is consistent with this bug, but historical `virtual_sdcard.file_position` was not captured, so the exact runtime reported position cannot be reconstructed from file bytes alone.

## Safety-preserving change

New separately versioned `src/auto_xy_postprint_inline_footer_rc16.py` (old source release SHA pinned and unchanged) replaces the naive 2 KiB **from EOF** check with a read-only, one-time per-selected-file scan that locates the exact unique 64-hex-signed `AUTOXY_POSTPRINT_MEASURE TOKEN=...` line immediately before **original native `END_PRINT`**. After the unique END_PRINT, ONLY comments/blank lines and at most one strictly bounded terminal `M73 P0..100 [R...]` are accepted; any later executable motion, heat, cancel, duplicated signed command, wrong token, early/extra END_PRINT or unexpected command fails closed. The check still requires active virtual-SD filename matching exactly prepared file; printing state, six-gate RC16 protected FINISHING session, current fault clear, source `file_size` equal to its verified OS file size, exact saved SHA-selected file fingerprint, original generation nonce, one use and owner optical clearance. Now virtual-SD `file_position` must be a valid integer within [0,file_size] and at least `(actual signed line byte offset − 2048)`; Klipper read-ahead including comments-only footer may advance file_position to EOF. Genuine pre-terminal early replays remain refused. Full original camera temperature/VAOC/motor/offset checks and native END_PRINT remain unchanged.

`get_status` now explicitly exposes `terminal_position_proof='SIGNED_INLINE_ANCHOR_V2'`, so source installation cannot falsely claim upgraded runtime was loaded merely from source bytes.

## Owner-first minimal deployment plan

New source-pinned `scripts/rc16_postprint_inline_footer_fix.py` provides just one optional Klipper addon file change: `/home/pi/auto_xy/klipper/auto_xy_postprint_rc16.py` old reviewed inline Git blob `8fc21568fa599a4191d5c549e4562c046298ac69` -> new candidate blob `5d64b029070991c48eb1d789253366129cb029c6` at exact immutable Git source commit `7fc75774198ebc9897663d29306b350d0116e3b6`. Existing original protected handoff may be reviewed v2.3 or PR58 variant, but is never edited; inline file worker must remain reviewed blob `b24ff8ffe6331eb31cb8c8779c895991efd9c6e6`. No `printer.cfg`, original RatOS END_PRINT, protected start, saved offsets or generated G-code is altered by installation. Maintains private 0700/0600 exact-source backup and phase receipt, owner no-new-prints acknowledgement, interactive SSH `sudo -v` BEFORE any file edit and required `sudo systemctl restart klipper` with native terminal password support, verified independently NEW stable Klipper service generation and loaded original SD/resume/native cancel guards + heater bed PID control and new explicit `SIGNED_INLINE_ANCHOR_V2` status proof. Verified original file/mode restoration and recovery restart on failure. No physical movement or camera exposure from installer.

The read-only preflight now distinguishes an INACTIVE but retained last printed virtual-SD filename from an ACTIVE print. Under a fully ready guarded runtime, print_stats `standby/complete/cancelled`, virtual_sdcard.is_active FALSE, original protected handoff busy FALSE, VAOC inactive, NEXT OFF, saved faults clear and live heater PID control loaded, an old selected filename does not alone trigger a refusal. Any `printing`, `paused`, `error`, SD active, VAOC active, cancelled guards missing, unknown source SHA, fault flags or missing heater PID refuses. It does not silently reset virtual SD or send G-code. Operator remains responsible for physically idle printer and no new print start in the agreed maintenance interval.

## Offline acceptance tests

`tests/test_rc16_postprint_inline_large_comment_footer.py` reproduces 67k+ comment footer, unique signed line, original END_PRINT + M73, SD file position near marker and at EOF, 2048 permitted lag vs 2049 refusal, changed file fingerprint, duplicate/malformed tokens, wrong ordering, unsafe commands, Python3.9. `tests/test_rc16_postprint_inline_footer_upgrade.py` checks reviewed old/new source Git blobs in real disposable directory, one source-file atomic install/rollback, exact receipt recovery after simulated Klipper restart failure, owner-edited original/backups refusal, saved offsets and config unchanged, idle completed retained virtual-SD selection allowed, active/paused/error refused, restart argv without `-n`, loaded runtime proof, password input inherited. Neither test controls real hardware. The separate RC16 development workflow has historically failed; do not claim all workflows green.

Do not provide an owner download or install command until the final reviewed branch CI passes, PR merges and an immutable script SHA is pinned. No physical camera measurement has occurred in this iteration.
## PR #61 MERGED — source-pinned owner read-only first

Reviewed PR head `ccb69abe2f4e1310a080ae3b34b554d10ea81981` passed AutoXY RC15 dev5 offline review run 52646505784 (job 162920984663): **1046 Python tests executed, 5 skipped, zero failures**. Separate RC16 development workflow continues to fail; NOT all workflows passing. PR #61 merged as immutable Git SHA `2fa95856dc9843db898d4c86ac1b375958450d16`. New one-file install script source blob `d0cdf6e90201552511437f1aa27b469e3d74c16f`; new optional addon source blob `5d64b029070991c48eb1d789253366129cb029c6`. Source installer fetches new addon from immutable ancestor commit `7fc75774198ebc9897663d29306b350d0116e3b6`. No physical printer testing of this change has occurred.

**Do NOT run another optional postprint trial on the old code.** The generated-file worker and original protected handoff are intentionally unchanged. The owner must ensure that the previous print is physically finished, Klipper isn't printing/paused/error, heater targets are off and `AUTO_XY_POSTPRINT_NEXT_OFF` has been issued. Active print, SD, VAOC, saved faults or unexpected installed source versions must refuse installation; a retained inactive last-filename after a finished job is now accepted.

### READ-ONLY download and check

```bash
mkdir -p /home/pi/AutoXY_Diagnostics
curl -fL --retry 3 \
  https://raw.githubusercontent.com/peteoak/ratos-vaoc-auto-xy/2fa95856dc9843db898d4c86ac1b375958450d16/scripts/rc16_postprint_inline_footer_fix.py \
  -o /home/pi/AutoXY_Diagnostics/rc16_postprint_inline_footer_fix.py
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_inline_footer_fix.py check
```

Expected `READY_FOR_SUPERVISED_FOOTER_FIX`, `files=1`, runtime `INLINE_RUNTIME_IDLE_PROTECTED`, `changes_made=false`. If not, STOP; no arbitrary `SDCARD_RESET_FILE`, saved-offset edit or unsupervised rollback. A read-only preflight cannot establish physical clearance.

### Operator-supervised ONE-file installation (only AFTER successful check)

Owner is responsible for no other print starting until post-restart status is verified. SSH session must support interactive sudo password prompt. No exclusive software maintenance lock is required.

```bash
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_inline_footer_fix.py install \
  --ack-idle-maintenance-window
```

Expected `NEW_RUNTIME_VERIFIED` with source `SIGNED_TERMINAL_RUNTIME_MODULE_VERIFIED`, private `inline-footer-one-file-.../receipt.json` recovery path, no physical nozzle/camera test claim. Exactly ONE file changed: `/home/pi/auto_xy/klipper/auto_xy_postprint_rc16.py`. Original RatOS END_PRINT, protected original handoff, G-code generated-file worker, printer.cfg / SAVE_CONFIG and saved XY/Z offsets untouched. Requires interactive `sudo -v`, `sudo systemctl restart klipper` WITHOUT `-n`, new stable service generation and new `SIGNED_INLINE_ANCHOR_V2` loaded status proof.

### READ-ONLY post-install status

```bash
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_inline_footer_fix.py status
```

Expected `FOOTER_FIX_ALREADY_PRESENT`, runtime `SIGNED_TERMINAL_RUNTIME_IDLE_PROTECTED`, exact source hashes and original protected guards. Do not opt in to a print if any guard failed.

### Exact private-receipt rollback, only if actually needed

After refusal, first inspect the script's reported source/runtime failure phase and receipt: the installer might already have restored the original source and restarted Klipper. Do not blindly retry. If manual rollback is necessary with the printer physically idle, substitute the EXACT private receipt location emitted by the install:

```bash
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_inline_footer_fix.py rollback \
  --ack-idle-maintenance-window \
  --receipt /home/pi/AutoXY_Postprint_RC16_Backups/inline-footer-one-file-ACTUAL/receipt.json
```

Expected `ORIGINAL_RUNTIME_VERIFIED`, using original exact source blob `8fc21568fa599a4191d5c549e4562c046298ac69` and existing worker/handoff unchanged. `--ack-offline-recovery` is only for truly unavailable Klipper and independently verified physical idle, not bypassing known active/selected work. Retain private receipts.

### Future hardware verification

After `status` confirms installation, a single operator-selected safe low-profile independent T0/T1 print may test camera XY twice at print end. The user is responsible for physically safe finished-part travel. Passing software tests and source verification does not establish safe motion or correct camera offset on physical RatRig. Real 67,377-byte footer may coexist with Klipper read-ahead, so hardware runtime proof is still required.