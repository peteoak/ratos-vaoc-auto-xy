# RC16 postprint: preserve Klipper SAVE_CONFIG auto-generated PID settings

**28 December 2026 — corrected source under offline review, NOT installed on printer.**

Owner provided independent fresh Moonraker read-only state after failed v2.2 install and rollback:

- `State: ready`, `State message: Printer is ready`.
- `Heater bed section loaded: True`, `Heater bed control loaded: True`.
- `Original AutoXY gate loaded: True`, `Original RC16 handoff loaded: True`.
- `Post-print addon loaded: False`.
- Private receipt `20261227T122557-20d2acea373e3e95` ended at `ORIGINAL_RUNTIME_VERIFIED`, `ORIGINAL_HASHES_VERIFIED`, `ORIGINAL_RUNTIME_CONFIRMED`.
- Restored `printer.cfg`: a SAVE_CONFIG marker exists, but the experimental postprint include is **absent**. This is an excellent live recovery result. No further rollback or restart is indicated. It is NOT proof a postprint addon has ever succeeded or that printer hardware has been physically test-printed since recovery.

## Root-source defect and correction

Previous v2.2 source file transaction adapter unconditionally appended a non-autosaved `[include auto_xy_postprint_rc16.cfg]` directive at the *end* of `printer.cfg`. If the printer has a trailing `#*# <---------------------- SAVE_CONFIG ---------------------->` section, that placement violates Klipper's generated-config trailer contract and can make persisted heater PID `control = pid`, probe Z offset and other saved entries unavailable during Klipper configuration loading. The owner's missing `heater_bed control` Klipper error is consistent, but the exact modified v2.2 config from the failed installation was already rolled back and not independently inspected; do not claim that historical causation is physically proven.

New source-only `src/auto_xy_postprint_file_adapter_rc16.py` provides `with_postprint_include(cfg)` that inserts the include **immediately before** the exact SAVE_CONFIG marker when present and preserves the entire auto-generated trailer **byte-for-byte**, including saved bed PID, probe offsets, CRLF, other automatically generated entries and trailing newlines. Refuses multiple markers, unexpected active (non `#*#`) entries after the marker, an already-existing postprint include or malformed input. Original printer files are never rewritten until the existing strict exact-original SHA preflight, private backup and owner-idle checks succeed. The private rollback source receipt validates the SHA of the new, correctly positioned include and restores original bytes and permissions exactly.

New `tests/test_rc16_postprint_save_config_include.py` verifies byte-for-byte preservation of heater-bed PID `control`, `pid_Kp/Ki/Kd`, original saved probe offset, CRLF, strict refusal cases, real disposable-tempfile installation, private source rollback and a newly constructed process resuming the private recovery receipt. These are OFFLINE tests; no printer configuration changes have been made by this work.

## Release status

Historical PR40/v2/v2.1/v2.2 installer executables remain **SUSPENDED**. A future versioned v2.3 installer must embed the reviewed new transaction adapter and fully qualified complete tests; merely merging the changed source file into GitHub does NOT update or fix the versioned installer already downloaded on the Pi. Do not run any old installation command or perform speculative manual heater PID edits / SAVE_CONFIG. Continue protected original RC16 operation subject to normal printer preflight and fresh two-tool calibration.
