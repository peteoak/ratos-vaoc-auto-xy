# AutoXY — current development and printer-evidence snapshot

**Updated:** 28 November 2026, Pacific/Auckland  
**Project:** Automate Nozzle Calibration · RatRig V-Core 4 300 IDEX / RatOS 2.1 / Beacon / fixed USB VAOC camera  
**Source of truth:** [peteoak/ratos-vaoc-auto-xy](https://github.com/peteoak/ratos-vaoc-auto-xy) `main`

> **Read with** [DEVELOPMENT_HANDOVER.md](DEVELOPMENT_HANDOVER.md). This file is a **dated snapshot**, not proof of the printer's installed software. On every new chat inspect the latest `main` commit, applicable PR/CI and version-pinned source. Only the owner's installed hashes and hardware observations establish printer state.

## At a glance

| Item | Status at this snapshot |
| --- | --- |
| Development line | **RC16**; controller reports `0.5.0-rc16-dev1` in repository configuration |
| Release classification | **Supervised development/release candidate**; **not** hardware-qualified for unattended protected two-tool printing |
| Latest pre-handover source merge | `b1bcf92406b63b70bfcf18066bffc88802e45b63` (PR #15, 27 Nov; legacy Trial04 interceptor retirement) |
| Previous detector merge | `7724b4eea0081da25c89f18bf51a472bccf35c90` (PR #14; strict local annular corroboration) |
| Latest known CI on source PR | PR #15, **422 tests run; 5 skipped; CI passed** (offline test suite) |
| Installed version / legacy import | 10 checked installed RC16 files matched `main` at 28 Nov audit; Trial04 import symlink removal **confirmed on Pi**; other update installation history inferred only where directly verified |
| Recent owner-confirmed print observation | A subsequent print started and **automatic XY calibration succeeded without manual VAOC** (26 Nov), but installed code revision not established |
| Recent adverse observation | 27 Nov COPY print correctly captured `TOTAL_TOOLSHIFTS=0` yet legacy Trial04 still staged it as `AutoXY_...gcode` |
| New ChatGPT continuity | [Engineering handover](DEVELOPMENT_HANDOVER.md) and this status file exist in GitHub; ChatGPT Project instructions are managed separately |

## 28 November 2026 — no-delete external backup phase prepared

To protect irreplaceable printer configuration and commissioned geometry before reclaiming further historical storage, a separate **no-delete** archiver has been added at `scripts/rc16_archive_historical_backups.py`, with [operator guide](RC16_HISTORICAL_BACKUP_ARCHIVE.md). It inventories and preserves exactly three historical directories (`autoxy-pre-uninstall-20261102-040312`, `autoxy-factory-backups`, `autoxy-quarantine-rc15-dev5-20261102`) plus the **three surviving** current-config `config-*.zip` archives.

`plan` is read-only; `archive --drive` requires a separately mounted filesystem, writes directly to that destination and independently SHA256-verifies each file and tar member, preserving symlinks and metadata, with no temporary archive written on the Pi. `verify --archive-dir` re-checks archives and source equality. This tool cannot remove source files or change active AutoXY, native RatOS, offsets or G-code. A small audited receipt is stored **only on the external device** and may include private filenames.

**Status:** implemented and offline tested, **not yet run on the owner Pi**, and **no external backup is confirmed**. The old `4.40 GB` historical directory figure preceded the deletion of ~2.24 GB of duplicate ZIPs and is now stale. No further historical directory deletion is approved. Next action: confirm a physically independent USB/network destination; run `plan`; then archive and verify all four groups under supervised owner access. Treat any failure or changed-source warning as a stop condition.

## 28 November 2026 — seven obsolete RC15 ZIP packages retired on printer (owner confirmed)

The owner ran `scripts/rc16_loose_zip_cleanup.py check` and supplied the exact plan at `/home/pi/AutoXY_Zip_Package_Plan_20261128T102009147506Z.json`. It identified **seven** root-level historical RC15 ZIPs totalling **2,104,784 bytes**. The first removal attempt used a placeholder plan name and **refused without deletion**. The owner then ran `remove --plan` against the exact plan, entered `DELETE OLD PACKAGES`, and supplied seven `REMOVED` lines. The script printed `No AutoXY/Klipper active files, config, backups, references or G-code changed.` Receipt: `/home/pi/auto_xy/rollbacks/zip-package-retirement-20261128T102222612699Z.json`.

**Confirmed filesystem outcome:** Seven scoped, obsolete historical RC15 package ZIPs deleted from `/home/pi` with no reported errors, on the actual RatOS Pi. Their contents were **not** backed up off-device in this step and the metadata receipt is not a restore archive. Do not offer this operation as still pending or rerun this plan. Together with the three prior SHA256-verified duplicate config ZIP removals (2,243,046,213 bytes), the two on-printer ZIP cleanup operations unlinked **2,245,150,997 bytes** of archive data (~2.245 GB decimal, subject to disk block accounting).

**Still protected:** the three unique retained `/home/pi/printer_data/config/config-*.zip` archives, camera commissioning ZIPs, diagnostic ZIPs, active `auto_xy`, native RatOS, G-code and historical backup directories. The next substantial storage task is to **archive historical backups off the Pi, verify file integrity/uniqueness and only then propose narrowly bounded deletion**. No off-Pi backup confirmation yet.

## 28 November 2026 — reviewed optional legacy installer ZIP pruning (historical pre-execution plan)

Following the owner's verified removal of three duplicate config ZIPs, a separate, narrowly scoped `scripts/rc16_loose_zip_cleanup.py` was prepared for **seven small, known old RC15 download packages directly under /home/pi**. It offers read-only `check` and hash/inode/mtime-bound plan followed by interactive `remove`, and preserves all diagnostics, camera references, config ZIPs, active AutoXY code, rollback trees, historical backup directories, Klipper and G-code. The deletion receipt records exact file identities, **not a restorable copy**. The source and tests are [documented here](RC16_LOOSE_ZIP_CLEANUP.md).

**Printer execution status: not run**; small optional cleanup is independent of remaining ~4.4 GB historical backups, which require off-device verified archival before any deletion. No evidence of a newly intrusive active Klipper interceptor has arisen.

## 28 November 2026 — confirmed duplicate historical config ZIP cleanup

The owner ran an on-Pi SHA256 comparison of three **separate-inode, byte-identical** historical archive pairs in `/home/pi/printer_data/config/` and `/home/pi/autoxy-pre-uninstall-20261102-040312/config/`. Exact sizes: 1,281,689,218 B, 640,865,812 B and 320,491,183 B. The owner then ran a bounded, exact-name/expected-size/SHA256-verified removal script and supplied output confirming `PREFLIGHT PASS: 3 exact duplicates verified`, three `REMOVED` paths under the **pre-uninstall backup directory only**, and `DONE: Current config copies remain untouched`.

**Confirmed outcome:** 2,243,046,213 bytes (~2.24 GB / 2.09 GiB) of duplicate archive file data unlinked from the historical folder, with all three copies retained in the current config folder. Exact live filesystem free-space increase was not measured. No active AutoXY code, settings, references or firmware were modified by the script. **No separate off-Pi backup was confirmed**; do not delete the three retained config ZIPs until external copies are verified. Other historical folder/ZIP cleanup remains unapproved and requires a scoped review.

## 28 November 2026 — Trial04 dormant import symlink **retired on printer (owner verified)**

The owner ran the exact reviewed `scripts/rc16_retire_inactive_trial04_extension.py` from a pinned GitHub source at `/home/pi/AutoXY_RC16_Cleanup`. The actual Pi output confirms:
- `check`: **PRECHECK PASS**; legacy Trial04 was unloaded, RC16 guarded, exact expected symlink/source matched.
- `retire`: **RETIRED INACTIVE SYMLINK** at `/home/pi/klipper/klippy/extras/auto_xy_local_recovery.py`; original source at `/home/pi/auto_xy/klipper/auto_xy_local_recovery.py` retained; receipt stored at `/home/pi/auto_xy/rollbacks/retired-inactive-trial04-h1_8r5f6/receipt.json`.
- Owner's independent `test ! -e ... && test ! -L ...` and historical `test -f ...`: **both PASS**.
- Utility reports no Klipper restart and no changes to config, offsets or G-code. This is a **real printer-side filesystem confirmation** of the dormant symlink removal, not a new demonstration of print-start modes or dual-tool motion safety.

**Do not rerun the retirement** or restore the dormant link except for a justified, supervised rollback. Keep the receipt and original source. Next storage task: off-Pi, independently validated backups of three specific historical root-level directories totalling **4,400,944,978 bytes** at the audit snapshot. They have NOT been deleted and may contain unique recovery/commissioning data. [Reviewed cleanup classes and archive procedure](RC16_PRINTER_CLEANUP_REVIEW_20261128.md).

## 28 November 2026 — read-only installed-printer code and hook inventory

A legacy Trial04 print interceptor was shown to stage an unexpected COPY job on 27 November. Although the reviewed PR #15 retirement migration was merged, its **installation has not been confirmed**. The owner has requested a broader review of the Pi's installed AutoXY and RatOS print-start code and elimination of any similar intrusive duplicates.

A new **read-only** script, `scripts/rc16_printer_integrity_audit.py`, inventories active configuration includes, Klipper extension registrations and symlinks, source hashes against the RC16 source manifest, static print-hook candidates, selected startup references, and sanitised Moonraker state. It produces an inventory ZIP for private review; does not collect printer configuration values, G-code, camera frames, reference images, saved offsets or credentials and does not change any printer files. It is only the **inventory phase**: no installed printer report has yet been received or assessed.

Review instructions: [RC16 printer integrity audit](RC16_PRINTER_INTEGRITY_AUDIT.md). Next action: run this script on the Pi, review returned inventory, classify all suspected conflicts before proposing **separate**, reversible and narrowly scoped cleanup. Do not automatically remove all old files, alter Klipper source ownership or delete backups.

## 28 November 2026 — owner printer audit reviewed; dormant Trial04 import retirement prepared

Reviewed the owner-uploaded `AutoXY_Printer_Integrity_Audit_20261128_091706.zip` **privately** (SHA256 `690ea2b03b72d83f443a0b00a682d73abcea621450511cb5d21d76b7f563ae09`). No private inventory contents or printer config values were committed.

**Observed:** Klipper Ready; no active/selected print or native VAOC; RC16 handoff enabled/armed, SD/resume guards true and retention enabled. All **10** checked installed RC16 source blobs match the repository. The legacy Trial04 `auto_xy_local_recovery.py` source and Klipper import symlink remain on disk, but its configuration is not loaded. No additional AutoXY processor-hook or startup-service candidate was reported. This is a bounded static inventory, **not complete dynamic handler/security certification**.

**Action:** an exact-hash, safe-idle, rollback-receipted utility at `scripts/rc16_retire_inactive_trial04_extension.py` removes **only the dormant Klipper `extras` symlink** (not the source, native RatOS, config includes, offsets, G-code or camera refs). It performs pre/post checks and supports restore. **It has not been run on the printer.**

Historical backups occupying **4,400,944,978 bytes** across `autoxy-pre-uninstall-20261102-040312`, `autoxy-factory-backups` and `autoxy-quarantine-rc15-dev5-20261102` need off-Pi verified archives and exact reference review before deletion. The audit's `unreadable/outside include` warnings for RatOS/timelapse are scanner-boundary limitations, not grounds to change the native configuration. See [owner-specific cleanup review](RC16_PRINTER_CLEANUP_REVIEW_20261128.md).

## Latest completed GitHub changes

- **PR #15 — Trial04 conflict retirement**, merged as [`b1bcf924`](https://github.com/peteoak/ratos-vaoc-auto-xy/commit/b1bcf92406b63b70bfcf18066bffc88802e45b63): adds `scripts/rc16_retire_trial04_recovery.py`. This exact-source/symlink/idle/fault guard comments out *only* the old `[include auto_xy_local_recovery.cfg]` line, preserving the source, symlink, old config and all printer-specific settings, then verifies RC16 print/resume API guards after a Klipper restart. Includes rollback and regression tests. **No observed installation/verification yet.**
- **PR #14 — T0 annular false-negative fix**, merged as [`7724b4ee`](https://github.com/peteoak/ratos-vaoc-auto-xy/commit/7724b4eea0081da25c89f18bf51a472bccf35c90): normal-lit `two_stage_roi` detector may accept a unique commissioned Hough circle only if a *separate*, near-global-strength (>=96%) local annular peak corroborates it within the **existing 18px** geometric limit. Does not relax position/radius criteria, photo identity, low-light consensus or ambiguity policy. Adds `scripts/rc16_local_annular_refresh.py` and tests. **No confirmed installed hash**.
- **PR #13 — safe next-print fresh attempt after no-write failure**, merge `e3f5baeae8469940f4f920aa8f8ff3d2bd4d5028`: when an older held job was safely cancelled, unloaded and exited VAOC with **no offset write** and unchanged saved baseline, an in-memory certificate may allow the **next new protected print** to home/heatsoak/calibrate from scratch. All uncertain/written-offset failures remain latched.
- **PR #12 — persistent ON/OFF operator-owned**, merge `412f8dfa7d997e5fa2b31a3ecd10b7ada2f9ebde`: failure never switches off the user's saved AutoXY preference; clearer refusal messages and still-hard safety interlocks.
- **PR #11 — cancel/PREPARING cleanup**, merge `8563e0e740de5983909497e25faa15a65081d3dd`: avoid stale session/reset and direct `do_resume` error after cancellation. The later handoff revisions supersede previous one-off updater scripts.

Source inventory: [RC16_SOURCE_MANIFEST.json](RC16_SOURCE_MANIFEST.json). See [RC16_RELEASE_STATUS.md](RC16_RELEASE_STATUS.md) for earlier real-run report examples and [RC16_START_HERE.md](RC16_START_HERE.md) for release-specific instructions.

## Confirmed printer observations — not extrapolated

1. Multiple earlier owner-provided supervised RC16 logs and reports showed independent two-tool calibrations within **±0.030 mm X/Y**, using two verification cycles; these report the calibration stage, not necessarily full print completion.
2. A 25 November T0 preflight failed closed on two usable, normally lit frames. The nozzle circle was present; the global coarse annular matcher locked onto a residue/reflection feature and disagreed with the Hough circle. The held print was subsequently manually calibrated with **native VAOC** and guardedly continued.
3. On 26 November the user confirmed the next print both started and performed **automatic XY calibration with no manual VAOC**. This is a meaningful real-world success, but **cannot be attributed to PR #14** without matching the installed detector checksum.
4. On 27 November a **COPY** print's `START_PRINT` said `TOTAL_TOOLSHIFTS=0`, with no AutoXY calibration indicated. Nonetheless an installed **Trial04** `auto_xy_local_recovery.py` intercepted `PROCESS_GCODE_FILE`, staged the ~30 MB file as `AutoXY_...gcode` and emitted “AutoXY Recovery: print staged via RatOS”. The old extension's Klipper entry was a symlink and `printer.cfg` included its separate configuration. PR #15 is designed to retire this conflict **but is not yet printer-verified**.
5. The OrcaSlicer **2.5.2** unsupported-version warning in the same COPY console log is from **RatOS post-processing**, distinct from AutoXY calibration and the legacy Trial04 file-staging conflict.

## Immediate next action / handoff boundary

**Priority 1: supervised verify/retire legacy Trial04 duplication.** Before modifying the actual printer, ensure no active print, selected file, paused recovery, native VAOC or outstanding fault. Check the **actual installed source and handoff status**; run the exact compatible **read-only** `scripts/rc16_retire_trial04_recovery.py check` from the reviewed PR #15 commit, and proceed with its `install` only if safe and compatible. A failure/refusal is evidence to inspect, **not** permission to force deletion or disable guards. Verify after restart:

- RC16 handoff is `enabled` and `armed` with `sd_api_guarded=True` and `resume_api_guarded=True`; the Trial04 configuration is no longer loaded.
- COPY, MIRROR and independent one-tool jobs remain on **native RatOS**. No independent-camera calibration, no Trial04 `AutoXY_` copies or legacy “print staged via RatOS” recovery message.
- Independent **two-tool** print still follows guarded RC16 staging, physical rehome after motor-off, heatsoak, T0/T1 camera measurement, correction as needed and **two independent in-tolerance verifications**.
- Print cancel, recovery and protected file identity guards remain intact. Document **observed output** and installed hashes, not assumed outcomes.

**Priority 2: detector and physical repeatability.** If PR #14's exact detector source isn't installed, evaluate its version-pinned `check`/`install` only for that recognised RC16 configuration. Record real preflight images and movement accuracy; ensure T0 and T1 camera scale, correction direction/sign and post-home repeatability are reliable. Never treat geometric image recognition alone as proof of actual physical nozzle-axis accuracy.

**Priority 3: finish hardware safety matrix**, including native manual VAOC fallback, guarded cancel/resume, audited no-write fresh start, direct virtual-SD bypass, operator ON/OFF persistence, real low-light and 5xx camera errors, scale recapture, soft image quota/generation cleanup under pressure, and interrupted/failed upgrade rollback. See [RC16_SUPERVISED_QUALIFICATION.md](RC16_SUPERVISED_QUALIFICATION.md).

**Priority 4: beta images and compatibility.** Original unannotated beta tester nozzle frames and per-printer commissioned geometry are required to verify difficult two-circle detection. Review Pi-specific vision dependencies and RatOS/OrcaSlicer compatibility separately before broadening release claims.

## Installation and safety rules for the next chat

- GitHub `main` and a GitHub Actions success **do not install software** on the printer. User confirmation or on-printer read-only checks are required.
- Do not run a historical updater or a fresh RC15 installer on a running RC16 machine. Every update must pass **exact-source compatibility**, idle/unloaded/VAOC/fault gates and rollback preflight.
- The operator controls persistent ON/OFF. **FAULT/IN_PROGRESS** blocks unverified independent dual-tool prints even if AutoXY is ON. No raw `M24` or Resume after a held-failure.
- **Every** subsequent protected independent two-tool print after stepper disable requires new physical homing, heatsoak and live XY verification. Previous manual/automatic alignment is not reusable.
- For an **actual software release**, provide revision-pinned download, preflight, install, verification and rollback commands. For this **documentation-only** handover change, no printer download/install is required.
- Do not publish private printer logs, local IPs, personal/customer files, raw camera frames or saved printer-specific offsets in a public GitHub handover.

## Maintenance

After each meaningful merge or new real printer test, update this file with **dated** code commit/CI, installed-state evidence, supervised findings, outstanding risks and a single recommended next action; update [DEVELOPMENT_HANDOVER.md](DEVELOPMENT_HANDOVER.md) when a durable architecture or safety rule changes. Preserve the existing RC15 archived release/manifest.

**New-chat starting instruction:** “Continue AutoXY. Read `docs/DEVELOPMENT_HANDOVER.md` and `docs/CURRENT_STATUS.md`, inspect current `main` and relevant CI, and continue the highest-priority unresolved work without assuming any GitHub update was installed.”

## 28 November 2026 — archive integrity hardening pending validation (PR #25)

A draft branch adds explicit source-to-archive modification timestamp checks and confines archived tar hardlinks to inventoried regular-file targets. It includes negative tests for a tampered timestamp and an external hardlink target. **PR #25 is unmerged and CI status is not yet confirmed.** This does not change print execution, printer installation or backup source files. No actual USB/archive run has been confirmed; no new cleanup/deletion is authorised.

## 29 November 2026 — owner inventory confirmed; Windows network archive candidate

Owner ran the 5db9a0f archive tool's `plan` on the Pi. It returned: pre-uninstall **789,665,990 B / 7,868 files**, factory-backups **715,990,122 B / 1,461 files**, RC15 quarantine **652,242,653 B / 4,700 files**, retained config ZIPs **2,243,046,213 B / 3 files**; combined **4,400,944,978 B / 14,032 files**. It reported no files written/deleted. The owner cannot connect a USB drive because the printer has no spare USB ports. An SSH-to-Windows archive streaming candidate and PC receipt verifier have therefore been developed on draft PR #25; see [Windows network backup guide](RC16_PC_NETWORK_BACKUP.md). The printer has not run the network-stream operation; no off-device backup is confirmed and no unique-backup deletion is authorised. Fresh automated test/CI evidence must be checked on the final revision before directing use.

**29 November 2026 — PR #25 merged and tested:** Windows SSH historical-backup streaming and archive integrity hardening merged as `264b9bf2b282e26d6b2d531687c32a02b1a56dd4`. GitHub CI for tested head `317feb4ef30afe82468a468fae17af89e8742bbf` completed successfully: **469 tests executed, 5 skipped, zero failures** (workflow 46138969569). Owner's Pi read-only plan is confirmed; **Windows transfer, saved receipt and independent PC archive verification are NOT yet confirmed**. No changes to installed printer calibration/print safety and no deletion of unique originals. See [Windows backup guide](RC16_PC_NETWORK_BACKUP.md).

## 3 December 2026 — Windows SSH archive partially completed

Owner observed successful pre-uninstall transfer and verification of 7,868 source files (703,091,044-byte compressed PC archive), then a connection closure on the following `factory-backups` SSH connection **before receipt of the protocol header**. Only `Connection closed by ... port 22` was in private stderr; no factory `.tar.gz` was created. Original backups remain protected, overall backup **incomplete**. Prepared a follow-up resumable PC tool branch with PC-side verified archive reuse, failure-artifact preservation, SSH keepalives and lower CPU priority. No automatic deletion or print-control changes. Diagnose persistent disconnects with read-only Pi evidence and do not assume the cause is known.

**3 December 2026 — PR #26 merged:** `229d80da5f10bf84a278944e2a447971f80b5d52` adds a resumable Windows-only backup client (recheck verified existing PC archive, preserve incomplete PC files, retry missing groups) and SSH keepalives plus `nice` to reduce resource contention. GitHub CI head `f9cb29eec473be2c888d93968eb33a8a1826dc53`: **472 executed, 5 skipped, PASS**, workflow 47087302123. The owner's `pre-uninstall` is PC-verified; `factory-backups` closed before a header, and the complete four-group off-Pi backup is NOT confirmed. No printer-side updated backup script or AutoXY print-process change is necessary for this PC-only client refresh. See [PC network backup](RC16_PC_NETWORK_BACKUP.md).

## 3 December 2026 — owner-confirmed Windows backup success and cleanup boundary

The owner resumed the SSH transfer and supplied the full Windows PowerShell output: `REUSING VERIFIED PC ARCHIVE: pre-uninstall`, `VERIFIED: factory-backups 1461 source files`, `VERIFIED: rc15-quarantine 4700 source files`, `VERIFIED: retained-config-zips 3 source files`, four `REVERIFIED` lines, `PASS: All four archives independently verified on this PC`, and `COMPLETE PC BACKUP`. Private local receipt path withheld from repository. The aggregate source inventory is **4,400,944,978 B / 14,032 regular files**. This is **real Windows-side successful archive verification**, not a second physically independent copy, not a restore drill and not printer-verified deletion.

The owner showed a printer configuration-directory listing containing the active `auto_xy_recommission_rc16_macros.cfg`, dormant `auto_xy_local_recovery.cfg`, various older loose AutoXY development ZIPs, test-era configuration backups, and `config-20261023-183344.zip`, `config-20261023-182815.zip`, `config-20261023-182734.zip`. **Only the first two named config ZIPs of these three are in the verified retained-config-zips group**; the third backed-up ZIP is `config-20260916-193926.zip`. Do not infer the small October 23 ZIP or the legacy loose ZIPs were archived. Active configuration and commissioning originals remain protected. Obtain exact filesystem paths, current hashes and active reference checks before any narrowly scoped retirement; no blanket deletion, especially of `*.cfg`, rollback receipts or referenced camera files.

## 4 December 2026 — owner inventory of loose configs; exact-pair retirement candidate

Owner ran read-only listing on the Pi: two large `printer_data/config` ZIPs (`config-20261023-183344.zip` **1,281,689,218 bytes**; `config-20261023-182815.zip` **640,865,812 bytes**) are exactly present, plus a separate small `config-20261023-182734.zip` **14,036 bytes**, ten historical `AutoXY_*.zip` files in config (combined ~808,799 bytes), active recommission macro, dormant local recovery config and older `.cfg` snapshots. `printer.cfg`'s direct legacy reference was commented; the legacy `.cfg` contains its own active-looking section, but current RC16 include/load must still be confirmed. The two large ZIPs were previously included and cryptographically verified in the completed four-group Windows backup. New draft exact-pair cleanup tools are in `scripts/rc16_retire_archived_config_zips.py` and `scripts/rc16_pc_verified_zip_retirement.py`; retirement is **not** printer-verified, no deletion observed, and all other filenames intentionally remain excluded. The Windows-side program must verify all four archived tar sets on the PC on each run, then supply only the two exact SHA256s to a live idle-guarded Pi verifier. The action requires explicit operator confirmation and a private local receipt. See [RC16 exact config ZIP retirement](RC16_EXACT_CONFIG_ZIP_RETIREMENT.md).

**4 December 2026 — exact two-ZIP retirement candidate merged:** PR #27 merged to `main` at `faaae596e9bd3543af5ee857e0725ea231ed3adb`; offline GitHub workflow 47092925383 ran **481 tests, 5 skipped, zero failures**. Paired Windows proof and Pi idle-guarded exact SHA256/size retirement scripts only apply to `config-20261023-183344.zip` and `config-20261023-182815.zip` (1,922,555,030 B total). The source Windows backup verified four groups, but no physical second independent copy, restored backup drill, Pi-side retirement check, or Pi-side deletion has yet been confirmed. Active configuration, unarchived small config ZIP, older AutoXY packages, historical settings and camera references remain excluded; see [exact configuration ZIP retirement guide](RC16_EXACT_CONFIG_ZIP_RETIREMENT.md).

## 21 December 2026 — owner-confirmed exact-pair cleanup preflight refusal (no deletion)

The owner ran the **Windows-side** `rc16_pc_verified_zip_retirement.py check` with the previously verified backup folder. It printed all four `REVERIFIED` groups and `PASS: All four archives independently verified on this PC`. The read-only **Pi-side** check then refused `[Errno 2] No such file or directory: '/home/pi/printer_data/config/config-20261023-183344.zip'` and the Windows controller reported `Printer declined check; do not force removal`. That large ZIP **was present** in the 3 December owner inventory, so the installed filesystem state has changed or that path is no longer present; **cause unknown**. No cleanup action is evidenced by this check. Do not run `retire`, restore a missing ZIP blindly, or infer the second October ZIP's status from this early abort. Next user action is a read-only exact-file existence/stat/receipt inspection on Pi, including the two target archives and the small unarchived October ZIP. The four-group Windows backup remains verified independently of the absent printer source, but source equality cannot be asserted for a missing file.

## 21 December 2026 — follow-up confirms exact two large ZIP originals absent; retirement receipt exists

The owner ran a read-only Pi inventory following the prior `check` refusal. Both `/home/pi/printer_data/config/config-20261023-183344.zip` (originally 1,281,689,218 B) and `config-20261023-182815.zip` (originally 640,865,812 B) are **MISSING**. One exact cleanup receipt is present at `/home/pi/auto_xy/rollbacks/rc16-archived-config-zip-retirement-20261203T111506985688Z.json`. The small unarchived `config-20261023-182734.zip` (14,036 B) and active `auto_xy_recommission_rc16_macros.cfg` (1,818 B) remain PRESENT; `auto_xy_local_recovery.cfg` (156 B) also remains present but is not established as loaded. Pi reports **206.62 GiB free**. The four-group archived Windows PC backup was independently reverified in the preceding command. This strongly supports completion of the narrowly scoped two-ZIP retirement, with approximately 1,922,555,030 source bytes no longer occupying the original paths. **Receipt content and exact process that unlinked the files have not been re-read**; the script writes its receipt before deletion, so receipt existence alone is not proof of finished removal. The simultaneous absence of both named originals is separately observed. `check` currently refuses when the originals are absent, as expected for a pre-deletion preflight; do **not** attempt `retire` again or restore the originals solely to satisfy preflight. Further cleanup is optional and should not distract from RC16 print-mode and physical safety qualification.

## 21 December 2026 — recent print calibration difficulties awaiting images

Owner reports several recent prints with troublesome automatic calibration. **No recent camera image or report bundle has yet been provided for these particular runs**; do not infer the cause from earlier November failures. A bounded, read-only collector `scripts/rc16_collect_recent_camera_runs.py` is under review for the ten most recent `print_gate_runs/*/report.json` folders, including raw/annotated JPEGs, concise index and bounded AutoXY log excerpts. It writes a separate private ZIP under `/home/pi` and leaves original results and printer runtime untouched. Retention may have removed older images; missing captures must not be interpreted as absent failure. Next step is to review the owner's private ZIP visually and compare it with `report.json`, then reproduce concrete failure classes offline without relaxing fail-closed detector protections.

**21 December 2026 — PR #28 merged:** bounded, read-only recent camera-run evidence collector `scripts/rc16_collect_recent_camera_runs.py` merged at `dc8f7fc4ef9a9b6f1c4f973f2777b9ee9fae4edc`. CI head `01a42ec61dac8ec5193c2296c6cb47eb8dac91ce` passed **487 tests, 5 skipped** (workflow 50729426652). Printer-side run and visual diagnosis remain outstanding. Source images and reports must be retrieved privately before attributing a failure to any detector algorithm or camera condition. Do not change active calibration code on the basis of missing evidence.

## 21 December 2026 — owner private camera bundle reviewed (December 11–18 captures)

Owner privately supplied `AutoXY_Recent_Camera_Runs_20261221T044032702551Z.zip` containing 10 run folders, 10 `report.json` files and 478 original/annotated camera JPEGs. **The private ZIP, raw captures, screenshots, personal configuration and saved offsets are NOT committed to GitHub.** Of the 10 runs, **five report `FAILED_DO_NOT_PRINT` and five report `CALIBRATED_AND_VAOC_EXITED`**; all five accepted alignment reports have two final in-tolerance verifications, but the report status alone does not prove a completed print. All five failures were terminal detector refusals after two image attempts; the latter failed before alignment correction, leaving the protected print stopped.

Visual review plus offline OpenCV Hough-circle replay isolated at least **two distinct failure classes**:

1. **Visible, unique nozzle-sized circle falsely rejected at the extreme of a commanded calibration sweep:** three failures occurred specifically at `cal_t0_y_+0.2` (twice) and `cal_t1_y_-0.2` (once). Original images show genuine rim geometry, and independent Hough and annular coarse estimates corroborate each other to within roughly 4–9 px. In these failing images the candidate centers were significantly displaced from the stationary commissioned reference, roughly 97–123 px for an illustrative reference near the recorded camera centre. Source inspection finds a fixed **96px** commissioned-centre Hough rejection gate in `src/auto_xy_detector_rc16.py`; it is not motion-aware even though a `±0.2 mm` calibration sweep shifts the image by about 60 px. This is a **strongly supported sweep-envelope/commissioned guard conflict**, not inherently a lighting failure. The precise T1 commissioned reference was not included in this ZIP and must be checked before a conclusive geometry patch.
2. **Physical filament obstructing the nozzle feature:** the remaining two failed scenes showed substantial material across the nozzle: one huge bright curled deposit during `cal_t0_x_+0.2` and one long bright filament strand crossing the nozzle at `preflight_t0`. No dependable unique Hough nozzle rim could be independently recovered for the obstructed frames. These should **continue to fail closed** and prompt nozzle cleaning/ooze mitigation; a naive global guard expansion could accept the bright blob or other wrong circle.

Images of the falsely rejected cases were **normally lit** (ROI means approximately 98–115), and the 18 December T1 scene was particularly clear. The generic `No plausible nozzle rim ... clean/focus/check lighting` message therefore conflates several fundamentally different failure mechanisms. A diagnostic-only explanation upgrade and motion-context-aware but strictly conservative candidate validation are proposed. Do **not** globally relax the fixed radius, proximity, independent coarse corroboration or ambiguity protections; retain the original photo-identity evidence rules. Require tests constructed from non-private synthetic fixtures and separately replay original private samples offline, with preserved fail-closed obstructed cases. No modified detector or gate code has been installed on the user's printer. Printer-assisted qualification is still necessary.
