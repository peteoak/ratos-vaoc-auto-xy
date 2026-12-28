# RC16 post-print: native virtual-SD open discards prepared terminal token

## 29 December 2026 — live symptom

Owner installed the exact M73-compatible worker-only hotfix (PR57), then reported from Mainsail: `Untrusted postprint completion command rejected: Untrusted/stale postprint success token`. **This is after the earlier external worker-stage failure was resolved enough to reach the generated terminal wrapper**. Treat as live trust-integrity failure, NOT as successful post-print camera XY verification, and DO NOT authorize a print or manually emit success wrapper/token. The print could have stopped before ordinary `END_PRINT` cleanup; confirm actual print_stats, virtual_sdcard, heater targets, and postprint status before any further actions. If an active/paused/failed job remains, use ordinary supervised Mainsail CANCEL_PRINT, not M24/RESUME or direct SD commands. Do not run another opt-in postprint print until a reviewed fix is actually installed.

## Root source finding

In the exact production addon `src/auto_xy_postprint_rc16.py`, trusted `accept_prepared_print` stores `_prepared={filename,sha,nonce,...}` BEFORE the native SDCARD_PRINT_FILE is called. The exact production handoff `src/auto_xy_ratos_handoff_rc16_postprint.py` calls that function, then `_authorised_sd_open(...)`. Klipper native virtual-SD `cmd_SDCARD_PRINT_FILE` emits `virtual_sdcard:reset_file` while opening the new file (explicitly documented by the RC16 handoff `_on_sd_reset`). The addon registered `_invalidate_on_event` for every reset_file, and its `_clear` erased `_prepared` unless `_end_active`; `_end_active` is necessarily false when selecting a fresh print. Consequently, the **legitimate native file-open reset can discard the just-issued authenticated nonce**. Later, the sealed terminal `AUTOXY_POSTPRINT_SUCCESS_END TOKEN=...` correctly rejects missing prep as `Untrusted/stale postprint success token`. That exact reset timing is a concrete architectural error; actual printer event trace was not collected, so do not claim sole physical cause proved.

## Minimal source-only correction

New separately versioned source-only pair (`src/auto_xy_postprint_rc16_sdreset_rc16.py`, `src/auto_xy_ratos_handoff_rc16_postprint_sdreset_rc16.py`) introduces an explicit, ephemeral `begin_native_sd_open(stage_name)` / `end_native_sd_open()` handshake. It is invoked ONLY inside an already authenticated, exact-file `accept_prepared_print` and around the coordinator's one-use protected `_authorised_sd_open`. The addon ignores **at most ONE `virtual_sdcard:reset_file` event during that precise native-open scope**, requiring matching selected filename, loaded hook and `handoff.busy`. Once native returns or throws, `finally` always revokes the exception. Any second reset (including during opening), later unload/reset, native CANCEL_PRINT, any new print, changed identity, loss of handoff busy status, or code outside the scope still clears `_prepared`, invalidates postprint origin/session and fails closed. Existing homing/motor-off invalidation still disables optical diagnostic but leaves authenticated terminal token available for ordinary `END_PRINT` as previously designed. Saved XY offsets, normal protected print start, other printer macros, thermal settings, original ratOS END_PRINT and optional NEXT OFF semantics are unchanged.

## Offline acceptance

`tests/test_rc16_postprint_sd_open_reset_token.py` exercises exact synthetic native open reset and late terminal callback, clear-after-open, two resets during open, wrong identity, non-busy/no-hook refusal, CANCEL_PRINT and true late SD reset invalidation, motor-off/rehome preserving only native cleanup possibility, and source-level try/finally balanced open scope. These are Python simulation tests; no real printer firmware restart, nozzle XY camera movement, heating, or print was performed by this PR. Future deployment MUST be a separate source-pinned two-file, private-backup transactional patch with the owner's established interactive `sudo systemctl restart klipper`; a worker-only hotfix cannot reload already imported Klipper Python controller objects. The currently installed PR57 M73 worker should not be rolled back merely because the loaded addon mishandled the authorized reset.

Do not circumvent stale-token refusal by accepting arbitrary tokens or terminal commands; do not manually run ordinary END_PRINT against an uncertain live print state. First establish safe idle/cooling and preserve any private receipt for restore.

**Preserving previous release source-pins:** The existing mainline `src/auto_xy_postprint_rc16.py` and `src/auto_xy_ratos_handoff_rc16_postprint.py` remain completely BYTE-IDENTICAL to the original v2.3 frozen source. This change uses new versioned file names so historical CI and strict immutable source manifest checks are not invalidated. A future owner patch must explicitly map the two new candidates onto the two existing installed module destinations and verify exact old/new Git blobs; changing the GitHub branch alone never installs anything.

## Exact source-pinned two-file supervised patch (offline development)

New standalone `scripts/rc16_postprint_sdreset_two_file_patch.py` deliberately does **NOT** re-run the full postprint v2.3 installer and does **NOT** change the M73 worker that the owner installed. It checks SHA/Git blobs for the two original Klipper modules from immutable v2.3 (`d073b459a14388629894437516516c408052b640` handoff; `5d53d135e5e08ae70100f2b23ec03c51876de675` addon), fetches the two separately versioned reviewed candidates (`71cc8cea1655fa0c76c3a32f929519067352f914`, `d82cea1b3d8f1273a728b8089bb25298563a5b95`) from immutable source revision `71274909af69bde879bd44c07d6734c2b69f9a6a`, and changes ONLY `/home/pi/auto_xy/klipper/auto_xy_ratos_handoff_rc16.py` and `/home/pi/auto_xy/klipper/auto_xy_postprint_rc16.py`.

The READ-ONLY `check` requires Klipper `ready`, loaded heater_bed.control, original protected handoff enabled/armed/SD/resume guarded, postprint enabled/native cancel guard and NEXT/clearance ack OFF, print_stats finished/standby, virtual SD not active **and not selected**, VAOC inactive, saved AutoXY fault/in-progress false, exact old or exact new sources, and a running systemd Klipper unit. A selected file from the failed end-marker requires ordinary supervised Mainsail CANCEL_PRINT/SD-unload first, not manual G-code bypass. The active test must be operator-controlled; no software exclusive maintenance lock is imposed.

The actual `install` requires interactive SSH TTY + `sudo -v` BEFORE source backup/write, uses exact `sudo systemctl restart klipper` with inherited terminal (no `-n`), verifies a changed, stable running systemd invocation and full reloaded protected Moonraker guard states. It saves both original modules and a private 0600 receipt in a new private 0700 directory and refuses modified source SHA/mode. Failure attempts exact private source restoration followed by original runtime restart verification. `rollback` uses the same exact receipt and checks both original backups plus no owner-edited installed files before writing either source; an explicitly acknowledged offline recovery path is permitted only for Klipper unavailable while the operator independently proves physical idle. No printer.cfg, SAVE_CONFIG, offsets, vision, M73 worker, G-code, camera or normal RatOS macros are modified.

Dedicated `tests/test_rc16_postprint_sdreset_two_file_patch.py` uses actual reviewed old/new source bytes and disposable temp directories to exercise read-only preflight, two-file atomic install, private receipt integrity and exact rollback, crash-interrupted partial state, owner-edited/mode mismatch refusal, failure before/after restart and saved offsets/printer.cfg preserved. Synthetic `_http` tests refuse a known selected virtual-SD print and rearmed NEXT. These offline tests do not provide permission for a new trial or constitute actual printer physical verification.

**Release boundary:** No download/installation should be recommended until offline CI, reviewed commit pin and live read-only state check are complete. The current owner should keep postprint disarmed, inspect whether a failed END_PRINT left the print/hotend active and avoid attempting another postprint test until this protected patch is actually applied and post-restart checks pass.

## PR #58 merged — reviewed source-pinned supervised two-file patch

PR #58 merged at immutable main commit `1bea0df578394d719ec9dd338f6353cf0e088fb4`, containing source-only code and tests. Reviewed branch head `9b81caed913be0418612fbef68ab4172f5fc8347` passed **990 tests run, 5 skipped, zero failures** in AutoXY RC15 dev5 offline review workflow 52371644102 job 161989120316; separate `.github/workflows/rc16-development.yml` remains failing. These are GitHub automated Python/disposable filesystem+fake service/Moonraker tests; actual owner's printer has NOT been patched or tested with the new code.

NEW standalone patch script Git blob `7675c8d43decebf8692cdd7ec39dedde9f0d8594`, download exactly pinned to `REV=1bea0df578394d719ec9dd338f6353cf0e088fb4`. The script itself uses **independently SHA-pinned candidate sources** from immutable earlier commit `71274909af69bde879bd44c07d6734c2b69f9a6a` (both candidates verified to exist at that Git revision).

### FIRST operator action: secure current state and READ-ONLY check

If last selected print hit terminal success-token error, ordinary END_PRINT might not have run. Check Mainsail state, heater targets and SD selection. If a job remains active/paused/error-selected, **supervise normal Mainsail Cancel Print and verify heater targets OFF**, not M24/RESUME, manually injected END_PRINT or a copied success nonce. Then Mainsail `AUTO_XY_POSTPRINT_NEXT_OFF`; check the next/clearance ack are false.

```bash
REV=1bea0df578394d719ec9dd338f6353cf0e088fb4
mkdir -p /home/pi/AutoXY_Diagnostics
curl -fL --retry 3 \
  "https://raw.githubusercontent.com/peteoak/ratos-vaoc-auto-xy/$REV/scripts/rc16_postprint_sdreset_two_file_patch.py" \
  -o /home/pi/AutoXY_Diagnostics/rc16_postprint_sdreset_two_file_patch.py
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_sdreset_two_file_patch.py check
```

Expected `READY_FOR_SUPERVISED_RESET_PATCH` and runtime `ORIGINAL_V23_RUNTIME_IDLE_PROTECTED`. This command is READ ONLY: no backup creation, G-code, password prompt or service restart. If it refuses, STOP; do not bypass failed protected SD/Vaoc/fault state.

### Owner-supervised install, only after check passes and printer physically idle

The owner is responsible for preventing ANY new prints for the whole update/recovery period, as agreed. Install touches exactly TWO source modules, NOT the already installed PR57 M73 worker, printer.cfg/SAVE_CONFIG, offsets, macros, RatOS native END_PRINT, camera or vision. SSH must have an interactive terminal for `sudo -v` password prompt; command uses exact `sudo systemctl restart klipper` and verifies a new running service generation and loaded guards.

```bash
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_sdreset_two_file_patch.py install \
  --ack-idle-maintenance-window
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_sdreset_two_file_patch.py check
```

Required first install result: `NEW_RUNTIME_VERIFIED` and exact private `receipt.json` path. Subsequent read-only check: `RESET_PATCH_ALREADY_PRESENT` with idle protected runtime and original heater_bed.control loaded. A successful source/loaded-runtime report DOES NOT establish actual safe optical postprint measurement; separate owner-supervised selected low profile two-tool trial is required later.

### Manual receipt rollback ONLY if needed

Do not blindly roll back on an apparent failure: the installer may already have restored original source and runtime. Read the exact emitted source/runtime phase and private receipt first. If exact review demands manual rollback, and the owner again ensures idle with no print starts:

```bash
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_sdreset_two_file_patch.py rollback \
  --ack-idle-maintenance-window \
  --receipt /home/pi/AutoXY_Postprint_RC16_Backups/sdreset-two-files-ACTUAL/receipt.json
```

Use the ACTUAL emitted receipt path, not the literal placeholder. An extra `--ack-offline-recovery` is reserved only for unavailable Klipper when the operator has independently verified the physical machine is idle and state can no longer be queried; do not use it to override known active print, SD, VAOC, or security guard failures. Recovery does not uninstall v2.3 or the independent PR57 M73 worker; it restores only these two patched source modules. On any unexpected refusal, stop and inspect receipt/files safely rather than rerun.
