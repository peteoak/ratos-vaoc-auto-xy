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