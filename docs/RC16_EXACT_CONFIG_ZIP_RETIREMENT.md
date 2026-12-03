# RC16 — exact archived configuration ZIP retirement

**Stage:** PR #27 merged at `faaae596e9bd3543af5ee857e0725ea231ed3adb`, offline CI passed 481 tests with 5 skipped, zero failures (workflow 47092925383). Printer-side `check` / `retire` remain unverified and depend on the exact owner's installed state.

Owner-confirmed Windows backup completed and independently verified all four source groups. The `retained-config-zips` group includes these **exact two** redundant original ZIPs:
- `/home/pi/printer_data/config/config-20261023-183344.zip`: 1,281,689,218 bytes
- `/home/pi/printer_data/config/config-20261023-182815.zip`: 640,865,812 bytes

Combined potential savings: **1,922,555,030 bytes** (1.92 GB decimal / 1.79 GiB).

### What remains protected

No other ZIP is eligible. In particular, `config-20261023-182734.zip` (14,036 bytes) is **not** in the verified four-group archive. The ten `AutoXY_*.zip` packages in the config directory, test backup `.cfg` files, dormant `auto_xy_local_recovery.cfg` and **active `auto_xy_recommission_rc16_macros.cfg`** are all excluded. No changes to Klipper/RatOS configuration, G-code, camera references, saved XY/Z offsets, native VAOC, macro includes or active worker modules.

### Safety contract

The Windows script `scripts/rc16_pc_verified_zip_retirement.py` reruns a **complete four-group local archive verification** (all tar members and SHA256) and extracts only the recorded hashes of the exact two filenames. It never transmits archive contents or any source configuration to the Pi. Its private proof travels through authenticated SSH standard input.

The Pi script `scripts/rc16_retire_archived_config_zips.py` confirms exact size, regular-file identity with no symlinks/hardlinks, unchanged device/inode/size/timestamps across SHA256 streaming, then compares the hash with the Windows proof. It requires Klipper Ready; print idle/unloaded; VAOC closed; RC16 both SD and resume API guards armed and nonbusy; no fault/in-progress/retry flags; and legacy Trial04 not loaded. It checks again immediately before each unlink. A private receipt in `/home/pi/auto_xy/rollbacks/` lists original hashes and exact names.

The PC command `check` performs the full proof and printer preflight and is **read only**; `retire` requires the explicit typed phrase **RETIRE TWO VERIFIED CONFIG ZIPS**. No wildcard delete, fallback cleanup or `sudo` exists. On a refusal no override is available. A receipt alone is not an archive: restoration requires the independently verified PC archive. A failure between the two exact unlinks may produce a partial retirement (with printed receipt); do not automatically retry, manually verify before any recovery.

A second independent physical PC/drive backup is advisable before deleting the Pi originals; the currently confirmed copy resides on one Windows computer. An archive digest check alone does not substitute for a restore drill. Printer-side operation is pending and is not implied by GitHub tests.

### Release commands

Provide the **exact tested and merged SHA**, not a moving branch. Run only after final source verification and printer idle confirmation.

**Pi SSH terminal — download retirement script only**:

```bash
REV="faaae596e9bd3543af5ee857e0725ea231ed3adb"
curl -fL --retry 3 "https://raw.githubusercontent.com/peteoak/ratos-vaoc-auto-xy/$REV/scripts/rc16_retire_archived_config_zips.py" -o /home/pi/AutoXY_Historical_Archive_Tool/rc16_retire_archived_config_zips.py
python3 -B -m py_compile /home/pi/AutoXY_Historical_Archive_Tool/rc16_retire_archived_config_zips.py
```

**Windows PowerShell — use the two existing matching backup modules from the earlier tested transfer and download only the small cleanup controller**:

```powershell
$Revision = "faaae596e9bd3543af5ee857e0725ea231ed3adb"
$ToolFolder = "$HOME\AutoXY_PC_Backup_Tool"
curl.exe -fL "https://raw.githubusercontent.com/peteoak/ratos-vaoc-auto-xy/$Revision/scripts/rc16_pc_verified_zip_retirement.py" -o "$ToolFolder\rc16_pc_verified_zip_retirement.py"
$ArchiveDir = "$HOME\Documents\AutoXY_Printer_Backups\AutoXY_PC_Backup_20261203T101140Z"
py -3 "$ToolFolder\rc16_pc_verified_zip_retirement.py" check --host RatOS.local --user pi --archive-dir "$ArchiveDir"
```

**Only after an explicit operator decision and successful `check`**, repeat the same command with `retire` instead of `check`. It asks for a distinctive human confirmation and then repeats the entire archive verification. Preserve the receipt.

**Read-only postcheck**:
```bash
python3 -B - <<'PY'
from pathlib import Path
root=Path('/home/pi/printer_data/config')
for name in ('config-20261023-183344.zip','config-20261023-182815.zip',
             'config-20261023-182734.zip','auto_xy_recommission_rc16_macros.cfg'):
    p=root/name
    print(name, 'PRESENT' if p.exists() or p.is_symlink() else 'ABSENT')
PY
```

Expected after successful retirement: two exact large ZIPs **ABSENT**; unarchived small ZIP and active macro **PRESENT**. For restoration, use a dedicated verified PC archive extraction procedure with correct original ownership/modes, and do not copy a truncated or unverified ZIP. The script intentionally does not attempt automatic restoration.
