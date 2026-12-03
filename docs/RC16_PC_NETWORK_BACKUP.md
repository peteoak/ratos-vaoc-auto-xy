# RC16: Windows network backup without a printer USB port

Status: merged in PR #25 at commit 264b9bf2b282e26d6b2d531687c32a02b1a56dd4; GitHub offline suite: 469 tests run, 5 skipped, PASS. Physical Windows-Pi transfer still not performed. No backup deletion or printer calibration changes.

The owner ran the read-only inventory on the actual Pi and confirmed four groups totaling 4,400,944,978 bytes and 14,032 files. This is source discovery, not yet a verified off-device backup.

The matched pair of scripts:
- scripts/rc16_archive_historical_backups.py: network-stream subcommand; read-only streaming via SSH, no archives staged on the Pi.
- scripts/rc16_pc_network_backup.py: receives all four streams onto Windows, verifies each archive, writes a private receipt only after all succeed, and independently re-verifies local copies.

Safety checks include bounded manifests, exact group allowlist, SHA256 source inventories, metadata and member checks, source hash recheck after streaming, required final completion marker, successful SSH process exit, and SHA256 archive verification. Streams are encrypted using SSH; validate the printer SSH host fingerprint. Archive files can include credentials, configuration and sensitive photos; never upload them or the receipts to public GitHub.

Requirements: Python 3 and OpenSSH on Windows, at least 6 GiB free, an SSH connection to the Pi. Run one-off commands below after substituting the pinned tested revision. No mounted USB drive required; no Pi files are deleted.

## Download on Pi SSH terminal

~~~bash
REV="264b9bf2b282e26d6b2d531687c32a02b1a56dd4"
mkdir -p /home/pi/AutoXY_Historical_Archive_Tool
curl -fL --retry 3 "https://raw.githubusercontent.com/peteoak/ratos-vaoc-auto-xy/$REV/scripts/rc16_archive_historical_backups.py" -o /home/pi/AutoXY_Historical_Archive_Tool/rc16_archive_historical_backups.py
python3 -B /home/pi/AutoXY_Historical_Archive_Tool/rc16_archive_historical_backups.py plan
~~~

## Windows PowerShell

~~~powershell
$Revision = "264b9bf2b282e26d6b2d531687c32a02b1a56dd4"
$ToolFolder = "$HOME\AutoXY_PC_Backup_Tool"
New-Item -ItemType Directory -Force -Path $ToolFolder | Out-Null
$Base = "https://raw.githubusercontent.com/peteoak/ratos-vaoc-auto-xy/$Revision/scripts"
curl.exe -fL "$Base/rc16_archive_historical_backups.py" -o "$ToolFolder\rc16_archive_historical_backups.py"
curl.exe -fL "$Base/rc16_pc_network_backup.py" -o "$ToolFolder\rc16_pc_network_backup.py"
py -3 --version
ssh -V
py -3 -m py_compile "$ToolFolder\rc16_archive_historical_backups.py" "$ToolFolder\rc16_pc_network_backup.py"
~~~

Check the Pi host fingerprint when connecting with ssh for the first time; never disable SSH host-key checking.

~~~powershell
$Destination = "$HOME\Documents\AutoXY_Printer_Backups"
New-Item -ItemType Directory -Force -Path $Destination | Out-Null
py -3 "$ToolFolder\rc16_pc_network_backup.py" pull --host <PI_HOST_OR_IP> --user pi --destination "$Destination"
~~~

The final line must include COMPLETE PC BACKUP with a real folder path. Reverify using that exact path:

~~~powershell
py -3 "$ToolFolder\rc16_pc_network_backup.py" verify --archive-dir "<ACTUAL_BACKUP_DIRECTORY>"
~~~

If a transfer fails, an incomplete PC folder is deliberately left behind, without a completed receipt. Diagnose the cause; do not mistake partial transfer for a valid backup. Preserve all original Pi sources. Another off-PC copy is recommended before considering any subsequent narrowly scoped historical cleanup.

## 3 December 2026 — interrupted SSH recovery

The Windows PC successfully transferred and verified `pre-uninstall` (7,868 source files, 703,091,044 B compressed), but the next connection terminated before a binary header was received for `factory-backups`. The PC-side SSH error file said `Connection closed by ... port 22`, with no factory archive file. This is not evidence of corruption of the first verified group; the cause of the early disconnect is not yet confirmed. Avoid copying printer IP addresses or private logs into GitHub.

The new `resume` command takes the exact incomplete `AutoXY_PC_Backup_*` directory. It re-verifies complete archives and manifests on the PC before reusing them, preserves any failed partial files with an `.incomplete-<timestamp>` suffix, and streams only missing groups. Existing source archives are never deleted or overwritten. The SSH client now requests server-alive keepalives while the Pi runs a low-CPU-priority source scan. Keepalives mitigate idle transport disconnections but cannot prevent SSH daemon restart, memory exhaustion or network failure.

Windows PowerShell, after updating **only** the Windows client to a new exact verified commit SHA:

~~~powershell
$ToolFolder = "$HOME\\AutoXY_PC_Backup_Tool"
$ArchiveDir = "$HOME\\Documents\\AutoXY_Printer_Backups\\AutoXY_PC_Backup_20261203T101140Z"
py -3 "$ToolFolder\\rc16_pc_network_backup.py" resume --host RatOS.local --user pi --archive-dir "$ArchiveDir"
~~~

If another early connection failure occurs, inspect the new private `factory-backups.ssh-stderr.txt` and run read-only `free -h`, `df -h /home/pi`, `uptime`, and `journalctl -u ssh --since '30 minutes ago' --no-pager | tail -n 40` on the Pi. Diagnose rather than blind-retry. Never infer hardware qualification or backup cleanup permission from this step.

### 3 December 2026 — tested retry release

PR #26 merged as `229d80da5f10bf84a278944e2a447971f80b5d52`. CI for head `f9cb29eec473be2c888d93968eb33a8a1826dc53` passed **472 tests, 5 skipped** (workflow 47087302123). Windows client may be replaced without modifying the Pi script; the network stream framing is unchanged. Download `scripts/rc16_pc_network_backup.py` at this exact commit, then use `resume --archive-dir` with the original incomplete directory. If a second transfer fails, collect only safe diagnostics; do not delete private backup groups.
