# AutoXY RC16 post-print — supervised v2.1 service restart verification

**27 December 2026. Source-only development until full tests pass and a new immutable revision is published.** The failed v2 and PR40 scripts are suspended and must never be rerun. The owner confirmed original RC16 source restoration, `ORIGINAL_RC16_IDLE_READY`, and postprint absent. Do not restart Klipper or roll back again solely to analyse historical v2 failure.

## Verified evidence and limitation

The owner’s private receipt proves that v2 successfully installed source files, attempted `sudo -n systemctl restart klipper` and raised before any post-restart loaded-runtime verification. Its source restore was SHA256 verified; the rollback's second service restart callback also raised before its verification, but a separate read-only check later found original runtime ready. Historical v2 discarded both command subtypes. A targeted read-only journal check returned **zero** Klipper unit messages for 27 December 05:55–06:30; current unit is `active/running` with `Result=success`, and noninteractive sudo policy for restart is allowed. Neither identifies the reason for the historical restart exceptions.

## Corrected source-only algorithm

New `src/auto_xy_postprint_service_generation_rc16.py` accepts **only** a different, stable, actually running systemd Klipper service incarnation than the one recorded before the explicit restart. It prefers systemd `InvocationID` and conservatively falls back to a changed `MainPID` if invocation identity is unsupported. It requires two consecutive matching new-generation observations. An old service still running, a service reporting `activating` or `failed`, an unknown original PID, or a restarted service with the same invocation can never be considered successful.

The new standalone `scripts/rc16_postprint_supervised_v21.py` keeps the identical source-pinned candidate files, private original backup, operator idle acknowledgement, protected SD/resume checks and exact source rollback from v2, but now:

- A read-only preflight checks that systemd's current Klipper service generation can be independently observed before **any** source change.
- It sends the **same sudo-policy-approved restart command** as before, without `--no-block` or an unverified sudo rule change.
- After a command return (including a bounded timeout or nonzero exit), it examines read-only `systemctl show` properties for up to a bounded interval. **A nonzero return or timeout cannot be silently treated as success**; only a verified *different and stable* systemd service generation may allow the normal, independent Klipper loaded-runtime acceptance to proceed.
- It still requires the postprint addon `ready_phase=HANDLERS_ARMED`, original protected print SD/resume guards, healthy native cancellation interposer and opt-in NEXT OFF after a candidate restart. Observing a new PID alone does **not** authorize a print or a postprint measurement.
- The original-source restore remains separate from restarting Klipper; if a second restart command reports an error but the original service actually starts a stable new generation and passes full original runtime checks, restoration can report `ORIGINAL_RUNTIME_VERIFIED`. If not, it correctly reports `ORIGINAL_RUNTIME_NOT_VERIFIED` while still identifying exact source-restored hashes.
- The CLI emits sanitized `restart_proof` entries (attempt number, safe command status, whether a new systemd generation was actually witnessed and whether it was reconciled). It does not expose process IDs, sudo output, private journals or saved nozzle offsets.
- The exact previously approved `--ack-idle-maintenance-window` and `--ack-supervised-postprint` flags remain mandatory. The owner, not software, prevents new prints during installation/rollback. Software still refuses detected active print/VAOC/SD and unresolved protected AutoXY faults.

These are **offline tests and a supervised installation candidate**; they cannot establish that the historical restart failure was caused by timeouts, race conditions, sudo policy or any particular Klipper service unit problem.

## Source and test boundaries

The six embedded backend modules are pinned by reviewed Git blob SHA. The ten candidate postprint modules/config files are independently pinned to immutable PR47. Automated unit tests exercise new/old `InvocationID`, stable and transient PID, missing properties, command nonzero/timeout with and without actual service restart, and source-level blocked/running printer checks; end-to-end tests apply the exact source changes in disposable temporary directories using fake Moonraker, systemctl and sudo. No physical printer restart, machine motion, nozzle camera captures or verification has occurred.

A new immutable v2.1 download/install/rollback command sequence will be published only after all available offline release tests pass. Until then the user should continue their restored original RC16 (subject to normal per-print protected checks) and **not run the failed v2 installer again**.
