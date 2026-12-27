# RC16 postprint v2.2 — interactive sudo restart and recovery

**28 December 2026 — source-only.** Historical PR40, v2 and v2.1 failed installers remain suspended. Owner's original RC16 sources were restored by SHA and the original runtime subsequently reported ready; postprint remained uninstalled.

## Operator's established restart procedure

The owner normally restarts Klipper using **sudo systemctl restart klipper**, with an SSH terminal available for any sudo password entry. The prior failed v2 and v2.1 scripts instead invoked **sudo -n systemctl restart klipper** with standard input redirected to /dev/null, forbidding an interactive password prompt. Both actual v2.1 restart commands returned exit code 1. This is consistent with a missing password prompt, but not definitive proof of the historical failure cause because stderr was not retained.

## Correction and fail-closed behavior

The new standalone scripts/rc16_postprint_supervised_v22.py preserves five original-source SHA256 preflight, ten immutable reviewed candidate file pins, private original/candidate backups, guarded Klipper loaded runtime checks, correct saved offset preservation, independent new systemd generation proof, and full transactional rollback.

Read-only CHECK never requests a password. It examines the original source/runtime and checks existing sudo -n -l policy only. The check output explicitly says interactive sudo authentication is required for installation.

Before installation backup or source writes, a real SSH terminal must exist. The installer runs sudo -v, inheriting terminal input and output so the owner can enter a password privately. If no TTY or sudo authentication fails, installation refuses before changing sources. The actual restart invokes sudo systemctl restart klipper **without -n**, with inherited terminal streams and a bounded timeout, then must prove a changed stable service generation and fully loaded protected print guards. Password and raw sudo output are never captured in reports.

Receipt-based rollback independently demands the same interactive TTY and sudo -v authorization BEFORE changing the first original file. Rollback's restart also uses the interactive command, and it still verifies original source hashes, restored runtime and guarded print APIs. No owner-specific password, unit configuration, unrelated file or saved nozzle offset is modified.

The owner remains responsible for no print starting during installation/rollback; the software refuses detected printing, virtual SD, native VAOC or protected handoff faults. No automatic maintenance lock is required. The prior systemd exit-one root cause remains unproven, and no physical postprint camera motion test has been carried out.

## Offline test scope

tests/test_rc16_postprint_supervised_v22_interactive.py uses real candidate/original bytes in disposable tempdirs, fake Moonraker, fake service restarts, and mocked sudo. It checks read-only policy without prompting, TTY refusal, literal sudo -v preauthorization with terminal stream inheritance, exact restart command without -n, refusal on wrong password, original-file rollback, and loaded runtime checks. These are offline tests, not printer qualification. Only after CI/merge should an immutable download revision and read-only preflight command be provided; the failed older installer files must never be rerun.
## PR #54 merged — source-pinned supervised release

PR #54 merged at immutable Git commit 71821485aa183d1e1ee65cb84d3c57cb6264a865. The reviewed head passed **912 automated tests executed, 5 skipped, zero failures** in the RC15 offline review workflow 52107839328 (job 161123662106). The separate RC16-development workflow remains unsuccessful; this is not a claim that all CI is green or that any printer was physically tested. The single-file v2.2 installer reviewed Git blob is `49e5d75f59e8991c64ba4cdddff1dba4f57908d1`.

**First owner operation: download and READ-ONLY CHECK.** No sudo password prompt occurs at this stage; the check does not restart Klipper or modify printer files.

```bash
REV=71821485aa183d1e1ee65cb84d3c57cb6264a865
mkdir -p /home/pi/AutoXY_Diagnostics
curl -fL --retry 3 \
  "https://raw.githubusercontent.com/peteoak/ratos-vaoc-auto-xy/$REV/scripts/rc16_postprint_supervised_v22.py" \
  -o /home/pi/AutoXY_Diagnostics/rc16_postprint_supervised_v22.py
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_supervised_v22.py check
```

Expected status `READY_FOR_OPERATOR_SUPERVISED_INSTALL` with original RC16 loaded and all five source digests. The read-only check will indicate `interactive_sudo_authorization_required_at_install=true`, which is expected, not a failed check.

**Only after the read-only check passes** and the owner independently commits to preventing ALL new print starts during installation/rollback, the FIRST supervised hardware installation command is:

```bash
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_supervised_v22.py install \
  --ack-idle-maintenance-window --ack-supervised-postprint
```

The installer demands an actual interactive SSH TTY and runs `sudo -v` before any code backups/changes. It may prompt for the owner's sudo password (enter privately at the terminal; do not share it in chat). It then issues `sudo systemctl restart klipper` with terminal streams inherited; an additional password prompt is possible if sudo authentication has expired. A successful source+restart+live protected runtime result must be `NEW_RUNTIME_VERIFIED`. Do not print if installation is refused.

Check after installation:

```bash
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_supervised_v22.py status
```

Expected status `POSTPRINT_RUNTIME_GUARDS_VERIFIED` with NEXT OFF. **A successful installed-runtime check is NOT a physical nozzle alignment verification.** Any post-print camera trial remains manually opted in for one selected safe two-tool job, owner-supervised for clearance.

If recovery is necessary, first consult the emitted phase/source/runtime result; source-restored/runtime-unverified is different from source-failed restore. Do not reflexively restart or run rollback again. Manual rollback uses the actual receipt path, with the owner maintaining physical idle and entering password if prompted:

```bash
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_supervised_v22.py rollback \
  --ack-idle-maintenance-window \
  --receipt /home/pi/AutoXY_Postprint_RC16_Backups/ACTUAL_RECEIPT_DIRECTORY/phase_receipt.json
```

An additional `--ack-offline-recovery` is only for actual broken/unknown Klipper runtime with independently verified physical idle, and never overrides known printing, paused, virtual-SD or active VAOC. Keep private backup/config files off GitHub. **Do not run suspended historical PR40, v2 or v2.1 installers.**
