# RC16 PostPrint — operator-supervised final-only optical trial

Date: 2026-12-31. This is an installable **software-supervised beta**, not a claim of physical camera verification.

The owner expressly accepts responsibility for selecting a finished print with safe fixed-camera travel. No arbitrary global motor-on changes or printer-exclusive maintenance lock. The actual live RatOS read-only macro audit confirmed an empty native `_USER_END_PRINT_PARK` hook after print flag reset and before IDEX M84, and the following exact SHA256 prefixes: END_PRINT ccb4189182322ce0d1d4, _VAOC_START b5f4a51f6c7e67374be7, _START_VAOC ed1d9974e32e3ecd63ca, _VAOC_END 64d8d63c6025701c1288, _VAOC_LOAD_TOOL 1650e031854280852da6, _VAOC_MOVE 651c6b1ee34536dde580.

The revised optional addon `src/auto_xy_postprint_operator_trial_rc16.py` permits camera movement for **one protected independent two-tool print only** after the owner's explicit `AUTO_XY_POSTPRINT_NEXT_ON ACK=1`, with every one of the exact original native macro SHA prefixes still matching, protected source nonce and both G-code markers, unchanged saved offsets, current enabled motion steppers and XYZ homed, no model-time homing/off, verified cancellation interposer, current camera temperatures and original RatOS END_PRINT owner hook. It deliberately does NOT claim a completed physical qualification. End-print measurement is final-only absolute T1 vs T0 from two independent T0/T1/T0 camera runs, no stale pre-homing drift, no corrections. Printing and next native END_PRINT remain in RatOS's control. After native END_PRINT, IDEX M84 remains as originally configured.

One transactional six-file install replaces only the optional postprint Klipper addon and adds five support modules. Original protected RC16 handoff, G-code generator worker, printer.cfg and SAVE_CONFIG, VAOC calibration, and native END_PRINT are untouched. Installer checks exact owner-original Git blob and all relevant helpers absent, backed up privately (0700 and 0600), interactively asks `sudo -v` before writes, uses operator-established `sudo systemctl restart klipper`, verifies NEW service generation and original SD/resume/cancel guards and new runtime, and rolls back to originals on errors. It refuses owner-changed files. It does not claim real camera motion was physically tested.

## Commands (replace REV only with verified release merge commit)

```bash
mkdir -p /home/pi/AutoXY_Diagnostics
REV=RELEASE_MERGE_SHA
curl -fL --retry 3 "https://raw.githubusercontent.com/peteoak/ratos-vaoc-auto-xy/$REV/scripts/rc16_postprint_operator_trial_upgrade.py" -o /home/pi/AutoXY_Diagnostics/rc16_postprint_operator_trial_upgrade.py
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_operator_trial_upgrade.py check
# only if READY_FOR_SUPERVISED_FINAL_ONLY_SOURCE_INSTALL:
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_operator_trial_upgrade.py install --ack-idle-maintenance-window
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_operator_trial_upgrade.py status
```

After verified installation and operator's own collision-clearance approval: Mainsail `AUTO_XY_POSTPRINT_NEXT_ON ACK=1`, then a normal independent T0/T1 print selected through existing protected AutoXY path. Expect a final-only XY reading or specific NOT_RUN reason, then native END_PRINT, motor-off, and print-complete; no saved-offset writes.

If necessary, with actual private install receipt path from install output, owner idle, `python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_operator_trial_upgrade.py rollback --ack-idle-maintenance-window --receipt /home/pi/AutoXY_Postprint_RC16_Backups/final-only-end-hook-ACTUAL/receipt.json`. Do not guess actual private receipt path. Any refusal means stop; don't attempt direct M24/RESUME or edited success tokens.

Automated fake Klipper/VAOC/source tests are NOT physical printer testing. The separate historical RC16 development CI remains not green.
