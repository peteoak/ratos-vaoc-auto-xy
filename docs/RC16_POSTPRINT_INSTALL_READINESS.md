# RC16 post-print XY diagnostics: read-only printer installation readiness

**Scope:** The post-print feature introduced as **PR #35 is an offline safety model only**, NOT an installable live camera solution. This script supports the necessary site-specific engineering checks and performs no printer changes.

## On the RatOS Pi (SSH), no sudo required

Run only while idle; the script itself neither moves the printer nor changes its state:

```bash
REV=<pinned-commit-sha-for-this-tool>
mkdir -p /home/pi/AutoXY_Diagnostics
curl -fL --retry 3 "https://raw.githubusercontent.com/peteoak/ratos-vaoc-auto-xy/$REV/scripts/rc16_postprint_install_preflight.py" -o /home/pi/AutoXY_Diagnostics/rc16_postprint_install_preflight.py
python3 -B -m py_compile /home/pi/AutoXY_Diagnostics/rc16_postprint_install_preflight.py
python3 -B /home/pi/AutoXY_Diagnostics/rc16_postprint_install_preflight.py
```

The script performs only two Moonraker loopback **GET** requests (object names and status) and a bounded, regular-file-only inventory of local `.cfg` files. It prints macro SHA256 prefixes and motion-command tokens without dumping private macros, saved offsets, camera URLs or passwords. It does **not** install the experimental lab, create files, issue G-code, change heaters, invoke homing or motor/VAOC movement, or control a print. `py_compile` will create a harmless Python bytecode cache next to the downloaded script; the script itself does not write anything. Use `python3 -B -m ast ...` if no cache is desired.

Moonraker config shows the active end hooks; the local config scan is supplementary source evidence only and cannot prove that an included file is loaded. No printer installed-state assumptions should be made from GitHub. The report deliberately always sets `ready_to_install_live_postprint_camera_motion=false` because it cannot physically prove a safe path around a completed printed object or that a terminal end marker and camera capture adapter exist.

## Information still needed before enabling live post-print XY

- Compare the **actual installed** RatOS 2.1 `END_PRINT` and `_USER_END_PRINT_PARK`, plus any user hook overrides. Native hook must remain intact. A cancelled job calls `END_PRINT` and must not initiate camera travel.
- Review the current protected-file generator to atomically bind a per-file terminal marker/one-use nonce to the normal end of a finished generated file. Do not treat calling END_PRINT as completion.
- Establish collision-safe toolhead and bed Z trajectory **with a printed object still on the bed**. The normal end Z hop cannot prove clearance over tall parts. The feature must skip/complete normally whenever full travel is unqualified.
- Confirm the post-retraction/post-heater-off temperatures, normal cooling time, independent T0/T1 image geometry, no-offset two-pass readings, and precise console report timing before `M84`.
- Create an exact-source, rollback-capable feature installer; safely qualify first on an empty bed and representative max-height prints. Do not install PR #35 as though it implements camera movement.

## Review semantics

Inspect the preflight JSON privately before sharing. It contains only bounded macro metadata, counts, and a status snapshot—not the full printer.cfg. No hardware testing was performed by this script. The experimental post-print macro names are **future** functionality; they will not appear from this diagnostic tool.
