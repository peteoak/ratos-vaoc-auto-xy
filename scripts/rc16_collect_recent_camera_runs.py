#!/usr/bin/env python3
"""Read-only source collection of recent AutoXY camera runs for private review.

Creates one separate ZIP in /home/pi; does not touch printer configuration,
camera, saved offsets, G-code, original images, or AutoXY run retention.
The ZIP can contain camera URLs, filenames, measurements and printer logs:
share privately, never commit to public GitHub.
"""
import argparse
from collections import deque
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import zipfile

RUN_NAME = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$')
LOG_PATTERN = re.compile(
    r'auto.?xy|vaoc|nozzle|camera|snapshot|verification|scale|calibrat|traceback',
    re.I)
IMAGE_TYPES = frozenset({'.jpg', '.jpeg', '.png', '.webp'})
MAX_IMAGES_PER_RUN = 250
MAX_FILE_BYTES = 32 * 1024 ** 2
MAX_REPORT_BYTES = 5 * 1024 ** 2
MAX_LOG_BYTES = 3 * 1024 ** 2


class Refuse(RuntimeError):
    pass


def require(value, message):
    if not value:
        raise Refuse(message)


def file_identity(st):
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def regular(path):
    return path.is_file() and not path.is_symlink()


def recent_runs(root, count):
    require(root.is_dir() and not root.is_symlink(),
            'AutoXY results directory missing or unsafe')
    candidates = []
    for folder in root.iterdir():
        if not RUN_NAME.fullmatch(folder.name) or folder.is_symlink() or not folder.is_dir():
            continue
        report = folder / 'report.json'
        if regular(report) and report.stat().st_size <= MAX_REPORT_BYTES:
            candidates.append((report.stat().st_mtime_ns, folder))
    return [folder for _, folder in sorted(candidates, reverse=True)[:count]]


def collect_files(root, count, max_total_bytes):
    selected = recent_runs(root, count)
    require(selected, 'No report.json files found under AutoXY print_gate_runs')
    files, index, total = [], [], 0
    for folder in selected:
        image_files = sorted(p for p in folder.iterdir()
                             if p.suffix.lower() in IMAGE_TYPES and regular(p))
        require(len(image_files) <= MAX_IMAGES_PER_RUN,
                'Too many images in '+folder.name+'; refusing incomplete package')
        report = folder / 'report.json'
        report_bytes = report.read_bytes()
        require(len(report_bytes) <= MAX_REPORT_BYTES,
                'Oversized AutoXY report')
        try:
            data = json.loads(report_bytes)
        except (UnicodeError, ValueError) as exc:
            raise Refuse('Invalid report for '+folder.name) from exc
        require(isinstance(data, dict), 'Invalid report format')
        included = [report] + image_files
        for path in included:
            stat = path.lstat()
            limit = MAX_REPORT_BYTES if path == report else MAX_FILE_BYTES
            require(stat.st_size <= limit, 'Oversized file: '+path.name)
            require(stat.st_nlink == 1, 'Hardlinked diagnostic file refused')
            total += stat.st_size
            require(total <= max_total_bytes,
                    'Recent camera runs exceed archive size budget; retry with --count 4')
            files.append((path, 'runs/'+folder.name+'/'+path.name, file_identity(stat)))
        index.append({'run': folder.name, 'status': str(data.get('status', 'UNKNOWN')),
                      'image_count': len(image_files),
                      'captures': len(data.get('captures') or []),
                      'capture_failures': len(data.get('capture_failures') or []),
                      'report_bytes': len(report_bytes)})
    return files, index


def read_log_tail(path):
    if not regular(path):
        return b''
    with path.open('rb') as source:
        size = source.seek(0, os.SEEK_END)
        source.seek(max(0, size - MAX_LOG_BYTES))
        data = source.read(MAX_LOG_BYTES)
    if size > MAX_LOG_BYTES:
        data = data.split(b'\n', 1)[-1]
    lines = data.decode('utf-8', errors='replace').splitlines()
    matched = [line[:2000] for line in lines if LOG_PATTERN.search(line)]
    # Only the most recent bounded matching lines; no complete printer log.
    return ('\n'.join(matched[-400:])+'\n').encode('utf-8') if matched else b''


def add_file(zf, path, archive_name, identity):
    require(regular(path), 'Source changed before archiving: '+archive_name)
    require(file_identity(path.lstat()) == identity,
            'Source changed before archiving: '+archive_name)
    sha = hashlib.sha256()
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
    with os.fdopen(fd, 'rb') as source, zf.open(archive_name, 'w') as out:
        require(file_identity(os.fstat(source.fileno())) == identity,
                'Source changed during opening: '+archive_name)
        while True:
            block = source.read(1024*1024)
            if not block:
                break
            sha.update(block)
            out.write(block)
        require(file_identity(os.fstat(source.fileno())) == identity,
                'Source changed during reading: '+archive_name)
    require(file_identity(path.lstat()) == identity,
            'Source changed during archiving: '+archive_name)
    return sha.hexdigest()


def create(root, output_dir, count=10, max_mib=350, log=None):
    files, index = collect_files(root, count, max_mib * 1024**2)
    require(output_dir.is_dir() and not output_dir.is_symlink(),
            'Output directory missing or unsafe')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    output = output_dir / ('AutoXY_Recent_Camera_Runs_'+stamp+'.zip')
    manifest = {}
    try:
        with zipfile.ZipFile(output, mode='x', compression=zipfile.ZIP_STORED,
                             allowZip64=True) as archive:
            for path, name, identity in files:
                manifest[name] = add_file(archive, path, name, identity)
            if log is not None:
                excerpt = read_log_tail(log)
                if excerpt:
                    archive.writestr('recent_klippy_autoxy.txt', excerpt)
            archive.writestr('run_index.json',
                             json.dumps(index, indent=2).encode('utf-8'))
            archive.writestr('diagnostic_sha256.json',
                             json.dumps(manifest, indent=2).encode('utf-8'))
    except BaseException:
        # Delete only this newly created *incomplete diagnostic ZIP*, never
        # any source run, captured image or pre-existing archive.
        output.unlink(missing_ok=True)
        raise
    print('RUNS:', len(index))
    for row in index:
        print('RUN:', row['run'], 'STATUS:', row['status'],
              'IMAGES:', row['image_count'], 'FAILED CAPTURES:', row['capture_failures'])
    print('ARCHIVE:', output)
    print('Original printer files: UNCHANGED. Review contents before sharing.')
    return output


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--count', type=int, default=10)
    parser.add_argument('--max-mib', type=int, default=350)
    parser.add_argument('--root', type=Path,
                        default=Path('/home/pi/auto_xy/print_gate_runs'))
    parser.add_argument('--output-dir', type=Path, default=Path('/home/pi'))
    parser.add_argument('--log', type=Path,
                        default=Path('/home/pi/printer_data/logs/klippy.log'))
    args = parser.parse_args(argv)
    try:
        require(1 <= args.count <= 20, 'Choose 1..20 recent runs')
        require(20 <= args.max_mib <= 500, 'Choose 20..500 MiB budget')
        create(args.root, args.output_dir, args.count, args.max_mib, args.log)
        return 0
    except (Refuse, OSError, ValueError, TypeError, zipfile.BadZipFile) as exc:
        print('REFUSED:', exc, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
