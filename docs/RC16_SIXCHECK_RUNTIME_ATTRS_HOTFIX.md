# RC16 simulated-print checkpoint runtime AttributeError — surgical repair

**3 January 2027**. Owner observed, during the first physical 5×20 simulated-print run:

```text
AutoXY stress stopped: 'AutoXYGate' object has no attribute 'report';
report: /home/pi/auto_xy/print_gate_runs/20270102-091057_simstress/simulation.json
```

## Root cause (confirmed from source)

`cmd_AUTOXY_STRESS_RUN` starts an independent **idle-console** experiment, never entering the normal `AUTO_XY_GATE` method. That ordinary calibration method creates `self.report`, `self.directory`, `self.phase`, `self.deadline`, `self.temp_guard_active`, `self.active`, `self.delta`, `self.base` and `self.count` as part of its run. The six-checkpoint implementation incorrectly assumed all existed in `_stress_checkpoint`:

```python
attrs={k:getattr(self,k) for k in (...,'report',...)}
```

The first absent `report` raised **before** native `_VAOC_START` or any optical camera capture, so **no checkpoint measurement was taken** in that attempt. The simulation's failure report and temporary-heater restoration still executed in the outer command. Nothing in this exception proves nozzle misalignment or mechanical drift. The diagnostic run was a real user-installed experiment, not merely a GitHub unit test.

## Exact fix

The four supported source variants replace that snapshot with **presence-preserving** source state:

```python
missing=object()
attrs={key:getattr(self,key,missing) for key in fields}
# initialize the camera checkpoint's own fields and run native VAOC
...
for key,value in attrs.items():
    if value is missing:
        if hasattr(self,key):delattr(self,key)
    else:
        setattr(self,key,value)
```

This permits a new idle stress experiment with no normal `AUTO_XY_GATE` state, retains existing field values when present, deletes temporary fields when originally absent, and performs the same cleanup after failures including camera exceptions. **No nozzle offset correction, 200mm toolpath, 5×20 toolchange schedule, six-checkpoint optical protocol, native RatOS/VAOC macro, original postprint feature, heater policy or 40% fan configuration changes.**

Regression tests explicitly simulate a never-calibrated gate with absent attributes, then exercise a native simulated camera checkpoint successfully and a camera failure, asserting both the native VAOC stop and exact return to the previous attribute presence. The full original/recovery and PR75-present/absent four source variants and private rollback are also regression-tested.

## Owner supervised one-file repair

Run only with the printer idle and no new print starting. **Do not force an upgrade if its `check` returns `REFUSED`; it must match one of the four exact known prior installed six-checkpoint sources.**

```bash
mkdir -p /home/pi/AutoXY_Diagnostics
REV=REVIEWED_MERGE_SHA
curl -fL --retry 3 \
 "https://raw.githubusercontent.com/peteoak/ratos-vaoc-auto-xy/$REV/scripts/rc16_sixcheck_runtime_attrs_repair.py" \
 -o /home/pi/AutoXY_Diagnostics/rc16_sixcheck_runtime_attrs_repair.py

python3 -B /home/pi/AutoXY_Diagnostics/rc16_sixcheck_runtime_attrs_repair.py check
# Expected READY_FOR_SIXCHECK_RUNTIME_REPAIR

python3 -B /home/pi/AutoXY_Diagnostics/rc16_sixcheck_runtime_attrs_repair.py install --ack-idle-maintenance-window
# Expected NEW_RUNTIME_VERIFIED; record private receipt path

python3 -B /home/pi/AutoXY_Diagnostics/rc16_sixcheck_runtime_attrs_repair.py status
# Expected SIXCHECK_RUNTIME_REPAIR_VERIFIED
```

The source-pinned installer checks exact protected handoff, print-worker, PR74 matched-postprint module and known gate source, makes an owner-only private backup/receipt, performs the project's required **interactive** `sudo systemctl restart klipper` and verifies a new live Klipper service generation. It **only** replaces `/home/pi/auto_xy/klipper/auto_xy_gate.py`; no config, RatOS macros, image evidence, nozzle saved offsets or original protected G-code are edited. All previous 5×20 feature functionality remains.

If rollback is required, use the **actual** private receipt path returned by the install:

```bash
python3 -B /home/pi/AutoXY_Diagnostics/rc16_sixcheck_runtime_attrs_repair.py rollback \
 --ack-idle-maintenance-window --receipt /ACTUAL/PRIVATE/receipt.json
```

After the supervised install, inspect Mainsail Klipper `ready`, ensure the print area remains clear, XYZ homed, and original FIXED T0/T1 camera targets at 125°C. The normal experiment command remains:

```gcode
AUTOXY_STRESS_RUN ACK=1
```

**No physical success claim:** only the user's previous attempt (which failed before first camera checkpoint) is confirmed. Tests using real physical camera motion and full five cycles require owner supervised verification. Retain the earlier failed private `simulation.json` and diagnostic logs for audit; no need to delete them.
