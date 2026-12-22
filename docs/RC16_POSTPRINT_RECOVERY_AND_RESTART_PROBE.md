# PR40 supervised post-print installer: service restart diagnostic after confirmed recovery

**23 December 2026 — ON-PRINTER RECOVERY COMPLETE.** The owner has supplied:

- Valid receipt audit `ORIGINALS_RESTORED`, all backups matching, zero unexpected files, new extension/config/symlink absent.
- All **13** live Moonraker checks TRUE: Klipper ready; original gate/handoff loaded, enabled and armed; protected SD/resume guarded; native VAOC inactive; virtual SD inactive; native END_PRINT loaded; no postprint addon; no saved AutoXY fault/in-progress flags.

Therefore the original configuration and its protected print-start software have been recovered and normal printing may resume. No further rollback, restart or installation is needed. Keep `/home/pi/AutoXY_Postprint_RC16_Backups/20261222T223740-56390731516e/` for historical recovery evidence.

## Why the original installer displayed two Refuse errors

The historical `scripts/rc16_postprint_supervised_install.py` performs `_restore()` followed by `_restart_klipper()` and `_mark_receipt()` inside the same `try` block. The second `Refuse` may have come from the service restart, but the code deliberately suppressed subprocess stdout/stderr and returned only exception *types*. The earlier installed-state forensic report proves all original filesystem files were restored, but does **not** identify the original install failure or exact second exception. It is incorrect to label that report as proof that the Klipper plugin failed, that sudo permissions were denied, or that hardware behaved in a particular way.

One possible root cause to investigate **without printer changes** is whether the original hard-coded `sudo -n systemctl restart klipper` command was permitted. Before a new installer is developed, run this entirely read-only probe only when convenient:

```bash
REV=832ae981a919753183d6a75a75678a19ab033a2e
mkdir -p /home/pi/AutoXY_Diagnostics
curl -fL --retry 3 \
  "https://raw.githubusercontent.com/peteoak/ratos-vaoc-auto-xy/$REV/scripts/rc16_postprint_restart_capability_audit.py" \
  -o /home/pi/AutoXY_Diagnostics/rc16_postprint_restart_capability_audit.py
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_restart_capability_audit.py
```

This script runs only service **read** queries (`systemctl is-active`, `systemctl is-enabled`) and a non-interactive **sudo permission-list query** (`sudo -n -l <systemctl> restart klipper`). It NEVER executes the restart and never changes printer software, offsets, camera or config. It emits only booleans/exit codes, not private sudo policy output, configuration or logs. A negative result suggests that method is not an option, but does not prove the past failure cause; a positive permission result also does not prove that an actual restart will work.

## Release gate before another installation

Do not rerun the obsolete PR40 beta installer. A replacement must (a) check service restart capability BEFORE writing any file, (b) preserve exact install and rollback failure phase/reasons in private backups, (c) persist a verified on-disk rollback receipt BEFORE attempting a second restart, so a restart error cannot be reported as a filesystem rollback failure, (d) always avoid modifying nozzle offsets and original G-code, (e) check active runtime handoff/source/macro/cancel protections after each restart, and (f) complete offline fake-service, failed-start and failed-rollback fault-injection tests before a supervised physical test. No one should infer that the user installed the postprint addon; they verified it is absent.
