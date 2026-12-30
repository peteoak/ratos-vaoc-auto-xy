# RC16 final-only postprint: integrated source and active RatOS VAOC compatibility boundary

**30 December 2026. Development status: source-only candidate, default OFF for live movement.** No owner printer installation, G-code execution or physical camera measurement has occurred for this branch.

## Why active-print native VAOC cannot yet be enabled

Authoritative RatOS 2.1.x sources audited in `Rat-OS/RatOS-configurator/configuration/macros/idex/vaoc.cfg` and `Rat-OS/RatOS-configuration/macros.cfg`: `_VAOC_START` delegates to `_START_VAOC`, which explicitly says `VAOC assumes it's called from a non-printing state` and does not promise restoration of exactly the previous state. It invokes `MAYBE_HOME`, clears G-code offsets with `SET_GCODE_OFFSET X=0 Y=0 Z=0`, changes named offsets and IDEX carriage/tool states, moves to the fixed camera control point and uses `SAVE_GCODE_STATE NAME=vaoc_state`. `_VAOC_END` restores that saved G-code state, offsets, tool selection, fan and related settings, but if interrupted during a file print it may leave the toolhead in another state and cannot promise safe continuation. The native macro is NOT a read-only camera API. The last known user printer may have RatOS overrides that differ from upstream. **Do not assume its actual macros match this upstream revision**.

Also reviewed native IDEX `END_PRINT`: it contains unconditional `M84` for dual_carriage printers, even though `variable_end_print_motors_off` is respected for non-IDEX printers. Consequently simply changing that variable will NOT keep the owner's IDEX motors on for an after-END_PRINT measurement. The previous blanket recommendation that RatOS does not block active-print VAOC was too optimistic. A signed command before END_PRINT can still reach the macro, but **safe motion in that printing context is not proven**.

## Developed source integration

`src/auto_xy_postprint_final_only_live_rc16.py` is a separate full Klipper addon candidate derived from already tested PR62; it preserves original one-print signed final marker and after-`AUTOXY_PRINT_FINISH` model boundary, original SD/resume guards, hardware cancellation interception, full SHA/fingerprint same-file and end-anchor proof, and untouched native RatOS END_PRINT. It no longer uses pre-homing camera error or motor signature for a pretend drift value. It instead checks present homed XYZ, current all motor enable proof and no later model-print home/off, same offsets, owner clearance and camera temps, and calls the pure PR65 coordinator with PR64 observer and independent evidence classifier. Any expected failure returns NOT_RUN and leaves the next G-code line as original END_PRINT. Native camera/VAOC exit uncertainty is marked as supervised recovery required. This is NOT an automatic print or camera calibration replacement, never writes saved nozzle offsets.

Crucial default: optional addon `native_vaoc_active_print_qualified` is **False** unless a separately reviewed printer configuration explicitly qualifies the current native VAOC macro and owner-controlled safe finished-part travel. It refuses before any native camera movement when false. Do NOT enable it until the actual printer macro source and finished-object clearance are reviewed and the full printer-specific route has been exercised under supervision; source-only offline tests are not permission to flip it.

Read-only Pi diagnostic `scripts/rc16_postprint_native_macro_readonly.py` queries Moonraker configfile + print/SD status and reports only macro source hash, existence and known risky command categories for `_VAOC_START`, `_START_VAOC`, `_VAOC_END`, `_VAOC_LOAD_TOOL`, `_VAOC_MOVE`, `END_PRINT`. It DOES NOT print user macro bodies, `SAVE_VARIABLE` offsets, raw G-code, IP addresses or secrets; does not execute any G-code, restart Klipper, touch files or change source settings. Source-only `src/auto_xy_postprint_native_macro_audit_rc16.py` models the same risks for offline tests.

## Actual printer readiness boundary

Even if current camera adapter passes mocked final-only observations, the real RatOS native _START_VAOC sequence may rehome, change physical positions or reset G-code offsets, and the pre-existing printed object may obstruct the camera route. To qualify an installable version, we need the actual printer's READ-ONLY macro fingerprint/risk data, current safe_z/camera controlpoint geometry without exposing sensitive saved offsets, and then independently owner-supervised low-profile T0/T1 trial. No printer connection is available to the developer through GitHub; do not claim these events have been tested. Keep owner responsibility for no new prints during a source upgrade, and preserve native motor-off after every ordinary completed print.

## Why no installer yet

Enabling the currently reviewed `_VAOC_START` directly inside an active protected file without confirming its context dependencies would violate the project's motion/state safeguards. An installer for this candidate could only deploy it with optical motion default OFF, making a false success claim. Instead, complete the read-only hardware qualification and then build a one-download source-pinned transactional installer matching the user's actual installed PR62 source SHA, saving exact original files/modes in a private receipt, using password-prompting `sudo systemctl restart klipper`, verifying new loaded addon+guards and exact source rollback.

Automated tests cover fake Klipper signed one-shot final-only path, historical pre-model RatOS rehome versus actual after-model motor-off, cancellation, current motor-homing proof, original untouched END_PRINT, native-macro risk recognition and refusal with movement disabled until qualified; not actual printer trials.

### Owner's ONE read-only diagnostic (when ready)

```bash
mkdir -p /home/pi/AutoXY_Diagnostics
curl -fL --retry 3 \
  https://raw.githubusercontent.com/peteoak/ratos-vaoc-auto-xy/REVIEWED_MERGE_SHA/scripts/rc16_postprint_native_macro_readonly.py \
  -o /home/pi/AutoXY_Diagnostics/rc16_postprint_native_macro_readonly.py
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_native_macro_readonly.py
```

Replace REVIEWED_MERGE_SHA only after final CI and verified merge. This is a diagnostic, NOT an installation or camera-movement macro.