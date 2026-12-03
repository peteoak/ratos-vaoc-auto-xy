#!/usr/bin/env python3
"""Windows/desktop SSH pull of AutoXY historical backup archives.

The printer reads and streams; archives and receipts exist only on this PC.
No delete capability. Requires Python 3 and Windows OpenSSH ssh.exe.
"""
import argparse
import datetime
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location(
    "autoxy_archive", HERE / "rc16_archive_historical_backups.py")
if not spec or not spec.loader:
    raise SystemExit("Missing companion rc16_archive_historical_backups.py")
archive = importlib.util.module_from_spec(spec)
spec.loader.exec_module(archive)

CHUNK = 4 * 1024 * 1024
MAX_MANIFEST = 15 * 1024 * 1024
MAX_STREAM = 32 * 1024 ** 3
REMOTE_PATH = "/home/pi/AutoXY_Historical_Archive_Tool/rc16_archive_historical_backups.py"


def sha256(path):
    return archive.digest(path)


def exactly(stream, count):
    result = bytearray()
    while len(result) < count:
        block = stream.read(min(CHUNK, count - len(result)))
        if not block:
            raise archive.Refuse("SSH stream truncated")
        result.extend(block)
    return bytes(result)


def receive(stream, dest, expected_group):
    """Parse framed stream, reject interrupted copy, verify tar members."""
    magic = exactly(stream, len(archive.NETWORK_MAGIC))
    archive.require(magic == archive.NETWORK_MAGIC, "Unexpected SSH stdout header")
    length_line = stream.readline(32)
    archive.require(length_line.endswith(b"\n") and
                    length_line[:-1].isdigit(), "Invalid stream manifest length")
    size = int(length_line[:-1])
    archive.require(0 < size <= MAX_MANIFEST, "Oversized stream manifest")
    snapshot = json.loads(exactly(stream, size))
    archive.require(snapshot.get("group") == expected_group and
                    isinstance(snapshot.get("entries"), dict) and
                    snapshot.get("bytes", -1) <= archive.MAX_BYTES,
                    "Unexpected source inventory")
    archive.require(not dest.exists(), "Refuse to overwrite existing archive")
    count = 0
    with dest.open("xb") as output:
        while True:
            part = stream.read(CHUNK)
            if not part:
                break
            count += len(part)
            archive.require(count <= MAX_STREAM, "Archive stream exceeded limit")
            output.write(part)
        output.flush()
        os.fsync(output.fileno())
    with dest.open("r+b") as output:
        archive.require(count > len(archive.NETWORK_DONE),
                        "Missing archive payload")
        output.seek(-len(archive.NETWORK_DONE), os.SEEK_END)
        archive.require(output.read() == archive.NETWORK_DONE,
                        "Missing completed source recheck footer")
        output.truncate(count - len(archive.NETWORK_DONE))
        output.flush()
        os.fsync(output.fileno())
    archive.verify_archive(snapshot, dest)
    return snapshot


def pull_group(host, user, group, target):
    # Fixed remote script path and allowlisted group: no user-supplied shell code.
    # A large source tree can be silent while hashing before its first
    # response byte. Keep the authenticated SSH transport alive while idle,
    # and run the read-only source scan at lower CPU priority on the Pi.
    command = ["ssh", "-T",
               "-o", "ServerAliveInterval=20",
               "-o", "ServerAliveCountMax=6",
               f"{user}@{host}",
               f"nice -n 10 python3 -B {REMOTE_PATH} network-stream --group {group}"]
    print("Pulling", group, "through SSH (archive stored on PC)", flush=True)
    tar_path = target / (group + ".tar.gz")
    with (target / (group + ".ssh-stderr.txt")).open("xb") as error:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=error)
        try:
            snapshot = receive(process.stdout, tar_path, group)
            process.stdout.close()
            code = process.wait()
            archive.require(code == 0, "SSH/source verification failed")
        except BaseException:
            if process.poll() is None:
                process.kill()
            process.wait()
            error.flush()
            # Keep the raw log on the PC. Surface a bounded excerpt to make
            # early failures (before the binary header) diagnosable.
            try:
                detail = (target / (group + ".ssh-stderr.txt")).read_text(
                    encoding="utf-8", errors="replace")[-2000:]
                if detail.strip():
                    print("SSH diagnostic (private PC log):\n" + detail,
                          file=sys.stderr)
            except OSError:
                pass
            raise
    # Write the private manifest only after successful SSH exit and tar check.
    (target / (group + ".manifest.json")).write_text(
        json.dumps(snapshot, sort_keys=True, indent=2), encoding="utf-8")
    print("VERIFIED:", group, snapshot["files"], "source files", flush=True)
    return {"archive": tar_path.name, "sha256": sha256(tar_path),
            "source_bytes": snapshot["bytes"], "source_files": snapshot["files"],
            "manifest": group + ".manifest.json"}



def resume_group(host, user, group, target):
    """Reuse only a completed, independently validated PC archive."""
    tar_path = target / (group + ".tar.gz")
    manifest_path = target / (group + ".manifest.json")
    if manifest_path.exists() or manifest_path.is_symlink():
        archive.require(manifest_path.is_file() and not manifest_path.is_symlink()
                        and tar_path.is_file() and not tar_path.is_symlink(),
                        "Incomplete/corrupt saved archive for "+group)
        archive.require(manifest_path.stat().st_size <= MAX_MANIFEST,
                        "Oversized saved manifest for "+group)
        snapshot = json.loads(manifest_path.read_text(encoding="utf-8"))
        archive.require(snapshot.get("group") == group,
                        "Mismatched saved backup group")
        archive.verify_archive(snapshot, tar_path)
        print("REUSING VERIFIED PC ARCHIVE:", group, flush=True)
        return {"archive": tar_path.name, "sha256": sha256(tar_path),
                "source_bytes": snapshot["bytes"], "source_files": snapshot["files"],
                "manifest": manifest_path.name}

    # A manifest is saved only after a successful remote process exit.
    # Preserve partial PC files under clearly marked names; never overwrite
    # them, and never change or delete any printer source.
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y%m%dT%H%M%S%fZ")
    for filename in (group + ".tar.gz", group + ".ssh-stderr.txt"):
        path = target / filename
        if path.exists() or path.is_symlink():
            archive.require(path.is_file() and not path.is_symlink(),
                            "Untrusted partial PC file: "+filename)
            incomplete = target / (filename + ".incomplete-" + stamp)
            path.rename(incomplete)
            print("Preserved failed PC transfer:", incomplete.name, flush=True)
    return pull_group(host, user, group, target)


def complete_set(host, user, target, *, resume):
    archive.require(target.is_dir() and not target.is_symlink(),
                    "Missing/untrusted PC backup folder")
    receipt = target / "receipt.json"
    archive.require(not receipt.exists() and not receipt.is_symlink(),
                    "Receipt already exists: run verify instead")
    reserve = 128 * 1024 ** 2 if resume else 6 * 1024 ** 3
    archive.require(shutil.disk_usage(target).free >= reserve,
                    "PC destination lacks free space for transfer")
    result = {"schema": 1, "policy": "PC_ONLY_NO_PI_WRITES",
              "created_utc": datetime.datetime.now(
                  datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ"),
              "groups": {}}
    for group in archive.GROUPS:
        if resume:
            result["groups"][group] = resume_group(host, user, group, target)
        else:
            result["groups"][group] = pull_group(host, user, group, target)
    with receipt.open("x", encoding="utf-8") as out:
        json.dump(result, out, indent=2, sort_keys=True)
        out.flush()
        os.fsync(out.fileno())
    verify_local(target)
    print("COMPLETE PC BACKUP:", target)
    print("All Pi originals preserved. No delete operation exists.")
    return 0


def verify_local(folder):
    receipt_path = folder / "receipt.json"
    archive.require(receipt_path.is_file() and not receipt_path.is_symlink(),
                    "Missing completed receipt")
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    archive.require(receipt.get("schema") == 1 and
                    receipt.get("policy") == "PC_ONLY_NO_PI_WRITES" and
                    set(receipt.get("groups", {})) == set(archive.GROUPS),
                    "Invalid/incomplete receipt")
    for group, info in receipt["groups"].items():
        archive.require(info["archive"] == group + ".tar.gz" and
                        info["manifest"] == group + ".manifest.json",
                        "Unexpected receipt file names")
        path = folder / info["archive"]
        manifest_path = folder / info["manifest"]
        archive.require(path.is_file() and not path.is_symlink() and
                        manifest_path.is_file() and not manifest_path.is_symlink(),
                        "Missing archive/manifest")
        archive.require(manifest_path.stat().st_size <= MAX_MANIFEST,
                        "Oversized private manifest")
        snapshot = json.loads(manifest_path.read_text(encoding="utf-8"))
        archive.require(snapshot.get("group") == group and
                        sha256(path) == info["sha256"], "Archive checksum mismatch")
        archive.verify_archive(snapshot, path)
        print("REVERIFIED:", group, flush=True)
    print("PASS: All four archives independently verified on this PC.")
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    pull = sub.add_parser("pull")
    pull.add_argument("--host", required=True)
    pull.add_argument("--user", default="pi")
    pull.add_argument("--destination", required=True)
    resume = sub.add_parser("resume", help="Continue a failed PC set without repeating verified groups")
    resume.add_argument("--archive-dir", required=True)
    resume.add_argument("--host", required=True)
    resume.add_argument("--user", default="pi")
    verify = sub.add_parser("verify")
    verify.add_argument("--archive-dir", required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == "verify":
            verify_local(Path(args.archive_dir))
            return 0
        archive.require(all(ch.isalnum() or ch in ".-_" for ch in args.host) and
                        all(ch.isalnum() or ch in "-_" for ch in args.user),
                        "Invalid SSH host/user")
        archive.require(shutil.which("ssh") is not None, "OpenSSH client not found")
        if args.action == "resume":
            target = Path(args.archive_dir).expanduser().resolve()
            archive.require(target.name.startswith("AutoXY_PC_Backup_"),
                            "Select the exact incomplete AutoXY PC backup folder")
            return complete_set(args.host, args.user, target, resume=True)
        dest = Path(args.destination).expanduser().resolve()
        archive.require(dest.is_dir(), "Create your destination folder first")
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        target = dest / ("AutoXY_PC_Backup_" + stamp)
        archive.require(shutil.disk_usage(dest).free >= 6 * 1024 ** 3,
                        "Destination needs at least 6 GiB free")
        target.mkdir(mode=0o700, exist_ok=False)
        return complete_set(args.host, args.user, target, resume=False)
    except (archive.Refuse, OSError, ValueError, KeyError,
            json.JSONDecodeError, subprocess.SubprocessError) as exc:
        print("REFUSED:", exc, file=sys.stderr)
        print("Pi source files remain untouched. Treat partial PC folder as incomplete.",
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
