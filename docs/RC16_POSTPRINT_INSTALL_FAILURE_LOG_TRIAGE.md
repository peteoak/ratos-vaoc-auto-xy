# RC16 — 23 December 2026 failed post-print beta installation: actual restart capability and log triage

## Grounded printer findings

The owner has already demonstrated a complete recovery: original handoff/worker/printer.cfg hashes match private backups, all eight new postprint assets and extension symlink are absent, and all **13 active Moonraker safety checks pass**. Klipper is ready, protected print handoff armed, SD/resume guarded, native END_PRINT present, no VAOC or file active, no saved AutoXY fault. **Normal original printing can resume without restart, rollback or further repair.** The original failed PR40 postprint installer remains SUSPENDED; post-print functionality is NOT installed.

On 23 December 2026, the owner ran the source-pinned read-only service probe. Exact results:

- `systemctl is-active --quiet klipper.service`: ran, return code 0.
- `systemctl is-enabled --quiet klipper.service`: ran, return code 0.
- `sudo -n -l <resolved-systemctl> restart klipper` **policy-only lookup**: ran, return code 0.
- `sudo_available=true`, `systemctl_available=true`, `user_is_root=false`, `service_was_not_restarted=true`.

Therefore the standard `klipper.service` is active/enabled, and sudo's policy check *allows* the non-interactive restart command under the current system policy. **Do not diagnose the earlier install failure as a missing sudo restart privilege.** The policy inquiry does not execute the restart, does not prove the historical exit status, and cannot prove the actual Klipper addon loaded. The old installer suppressed both the initial error and the error on the recovery path; root cause remains unknown.

## Read-only log evidence — no private source or credentials exposed

New `scripts/rc16_postprint_failed_install_log_audit.py` reads a bounded part of existing `klippy.log*` and a `journalctl --unit=klipper.service --since ... --until ... --no-pager --output=cat --lines=4000` **READ query only** around the actual recorded install time (`2026-12-22 22:37:40` as shown on the Pi). It classifies known Klipper module-load, config, Python exception, G-code command-registration and systemd service errors. It emits only fixed category names/counts, not real error lines, tracebacks, files, printer configurations, camera URLs or saved nozzle-offset data. It does not run service restarts, sudo, Klipper commands or save files. `tests/test_rc16_postprint_failed_install_log_audit.py` tests privacy, unsupported links, read-only journal subprocess, Python 3.9 grammar and no fabricated conclusions. **Journal timestamps are interpreted by the Pi's own timezone**, not automatically converted from the user's ChatGPT timezone.

Once merged, run:

```bash
REV=25cf323c587c0d035ccd756fa64c426c06a7c62f
curl -fL --retry 3 \
  "https://raw.githubusercontent.com/peteoak/ratos-vaoc-auto-xy/$REV/scripts/rc16_postprint_failed_install_log_audit.py" \
  -o /home/pi/AutoXY_Diagnostics/rc16_postprint_failed_install_log_audit.py
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_failed_install_log_audit.py
```

Share the resulting JSON classifications only. If the 22 Dec log was rotated/pruned and this read-only summary has no evidence, say so rather than invent the initial installation failure. After identifying actual errors, implement a new transaction with separately audited sources, a pretested Klipper addon ready-state, durable phase-accurate rollback receipts, validated loader/cancellation hooks and hardware-independent failure injection. Do not download, execute or recommend the old `rc16_postprint_supervised_install.py` installer again.
