# RC16 AutoXY postprint — native RatOS END_PRINT owner-hook architecture

## 30 December 2026 — source/architecture status

After the owner requested completion of the optional two-nozzle final XY measurement, authoritatively examined RatOS 2.1.x upstream `Rat-OS/RatOS-configurator/configuration/macros/idex/vaoc.cfg`, `configuration/macros/user-hooks.cfg` and `configuration/macros.cfg`. The true prerequisites were not evident from the previous optional inline prototype:

- Native `_START_VAOC` explicitly assumes **NONPRINTING** execution and uses MAYBE_HOME, SET_GCODE_OFFSET, named-offset reset, G-code state save/restore, IDEX mode/tool changes and safe-Z camera travel; therefore running `_VAOC_START` directly in the authenticated terminal G-code command while `START_PRINT.is_printing_gcode=True` is NOT qualified simply because `virtual_sdcard.is_active=True`.
- Native IDEX `END_PRINT` executes unconditional `M84` after `RESTORE_GCODE_STATE NAME=end_print_state`, irrespective of `RatOS.end_print_motors_off` (that variable applies to the non-IDEX branch). So globally setting `end_print_motors_off=False` would NOT leave an IDEX printer homed for a later optical measurement. Keep the owner's desired motor-off every print.
- Native `END_PRINT` sets `START_PRINT.is_printing_gcode=False` BEFORE its hooks. After turning off heaters and the native retract/Z-hop, it invokes `_USER_END_PRINT_PARK` BEFORE `_END_PRINT_PARK` and IDEX M84. On stock RatOS this user hook is EMPTY; the owner last verified its active size zero. This gives an **existing appropriate stage** to run an optional native VAOC while the printer still has motion authority, without overriding original `END_PRINT` or changing heater/motor defaults.

## Proposed final sequence

1. Original protected six-gate preprint AutoXY performs mandatory fresh homing, temperature, dual camera XY calibration and correction; ordinary prints not selected for optional postprint remain unchanged.
2. A one-print opted-in protected generated file has the existing nonce-signed `AUTOXY_POSTPRINT_PRINTING_BEGAN` marker after the protected start gate. Historical home before marker is NOT used as a drift baseline.
3. After the last model command, the existing signed `AUTOXY_POSTPRINT_MEASURE TOKEN=<nonce>` checks one-use printed file/nonce/fingerprint/terminal adjacency/owner and later motor/cancel guards, but **only arms a pending END_PRINT-hook diagnostic, with no motion or heater change**.
4. The original literal RatOS `END_PRINT` executes untouched; it sets `START_PRINT.is_printing_gcode=False`, turns heaters off and performs native retract/Z-hop. Existing empty `_USER_END_PRINT_PARK` is wrapped via source-reviewed Klipper ready-GCodeDispatch interposer, preserving the original hook exactly once, THEN invokes pending AutoXY optical check only when authenticated.
5. Optional qualified native VAOC moves to fixed camera only with owner-approved object clearance, currently homed XYZ+all steppers enabled, no post-model homing/off, no cancellation, full one-shot source evidence; two independent T0/T1/T0 sets with unique camera hashes classify absolute final XY, never fabricated pre/post drift; no saved offsets changed.
6. Expected camera failure reports NOT_RUN without throwing, allowing original RatOS `_END_PRINT_PARK`, M84, Beacon cleanup, chamber filter and native print completion to proceed. Emergency Klipper shutdown is not suppressible.

## Source changes (NOT installed)

`src/auto_xy_postprint_final_only_end_hook_rc16.py`: separate versioned optional Klipper addon; file marker only arms end-hook pending; `cmd_end_hook` is guarded by current `START_PRINT.is_printing_gcode is False`, exact one-use printed file, same nonce, protected original calibration status, current homed/motor signatures, original saved offsets, cancellation guard and an explicit `native_vaoc_active_print_qualified` config flag default FALSE. It delegates fresh final-only observer to PR63/64/65 modules; original pre-homing `_vision_session_invalid` is NEVER cleared. No global `END_PRINT` or `PRINT_FINISH_GATE` overrides. It logs final XY or specific NOT_RUN before native park/M84.

`src/auto_xy_postprint_user_end_hook_rc16.py`: attaches only to the **original empty** `_USER_END_PRINT_PARK` ready command, and refuses if native user hook is nonempty, not present, handler layout changes, or another party overwrites it. The original native handler runs exactly once first; the optional callback follows, exceptions fail closed. No edits to factory macro, `printer.cfg`, SAVE_CONFIG, or printed user file. The previous proposal to override a CFG macro was retired, and `config/auto_xy_postprint_rc16_endhook.cfg` removed from this branch. Cancellation interposer remains independent.

`scripts/rc16_postprint_native_macro_readonly.py`: standalone source-pinned owner Pi helper, read-only Moonraker queries for native macro existence/risk, loaded Klipper print state, and SHA fingerprints. It does NOT disclose actual private macro code, nozzle offsets, issue G-code, reboot or modify files. Until the owner supplies the active loaded macro evidence and physically approves clearance, this source must not be compiled into an active optical-motion release.

## Remaining true printer-specific hardware/firmware qualification

The RatOS 2.1 upstream macro assumes nonprinting, but actual printer macro customizations differ. Need confirm loaded `END_PRINT`, `_USER_END_PRINT_PARK`, `_VAOC_START`, `_START_VAOC`, `_VAOC_END`, `_VAOC_LOAD_TOOL`, `_VAOC_MOVE` active source with the read-only tool, native hook timing, safe_z vs printed object, actual VAOC control point/return path, and whether nested native VAOC during END_PRINT with `print_stats=printing` is accepted by this specific RatOS build. The user owns physical finished-part clearance and no new prints during maintenance. Source-only fake Klipper tests do not establish physical suitability. The source is intentionally default OFF and no installer is released until exact source pins, rollback and actual macro qualification are completed.

## Offline tests

`tests/test_rc16_postprint_final_only_end_hook.py` tests source-only terminal arming, native nonprinting flag before camera, last printer motor/cancel guards, no second token, no change in original native END_PRINT, and default OFF unqualified macro.
`tests/test_rc16_postprint_native_end_interceptor.py` tests exact original empty user hook chaining, nonempty owner macro refusal, unknown Klipper ready-handler layout, optional failure preserving native END_PRINT execution and preventing overwriting an owner-modified handler.
`tests/test_rc16_postprint_native_macro_audit.py` checks RatOS 2.1 actual risky commands and read-only tooling, source-only no print/motion authorization. Tests are simulated, not real printer.