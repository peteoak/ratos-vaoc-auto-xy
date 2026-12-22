# RC16 post-print supervised beta — exact installed source inventory

**22 December 2026. Read-only prerequisite, not an installation or printer qualification.**

The existing owner RatOS test confirms that AutoXY/handoff loaded, handoff armed, virtual-SD/resume guarded, printer idle, `_VAOC` inactive, and `_USER_END_PRINT_PARK` is an empty loaded hook. It does NOT establish the exact on-disk bytes that an RC16 post-print upgrade must replace or add. Future transactional upgrades must compare installed code SHA256 **before changing anything** and refuse unreviewed versions rather than overriding unknown local patches.

While printer is idle, download and run the standalone read-only fingerprint collector:

```bash
REV=fe91d812bb73aca3eccca71cda3cbb09c0a82d36
mkdir -p /home/pi/AutoXY_Diagnostics
curl -fL --retry 3 \
  "https://raw.githubusercontent.com/peteoak/ratos-vaoc-auto-xy/$REV/scripts/rc16_postprint_installed_source_audit.py" \
  -o /home/pi/AutoXY_Diagnostics/rc16_postprint_installed_source_audit.py
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_installed_source_audit.py
```

This reads only a fixed allowlist of small regular source files in `/home/pi/auto_xy/klipper`, `/home/pi/auto_xy/vision`, and `/home/pi/auto_xy/workers`. It refuses symlinks, hardlinks and unsafe parents, and reports only presence, size and SHA256. It does not print camera URL, private source contents, offset values, saved variables, G-code, logs, pictures or credentials. It does not contact Moonraker, run a G-code command, invoke VAOC or change settings. Treat a file's existence as source evidence **not** confirmation that Klipper loaded that file.

Please share the JSON output with the AutoXY development thread. Reconcile each observed hash against the exact known installed build and GitHub source inventory, then choose the correct targeted source-pinned upgrade path. **No installed file should be blindly overwritten.** After upgrading, verify both actual loaded plugin version/config and the original native print gates, then physically qualify supervisor-selected postprint camera motion with a deliberately safe test print. Until then, the macro remains unavailable and the default remains OFF.

Expected statuses: `SOURCE_PRESENT`, `NOT_PRESENT`, `NOT_SAFE_REGULAR_SOURCE`, `SYMLINK_PATH`, `EMPTY_OR_OVERSIZED_SOURCE`, `CANNOT_READ`. Different valid installed hashes are grounds for investigation, not an instruction to reinstall or wipe backups.
