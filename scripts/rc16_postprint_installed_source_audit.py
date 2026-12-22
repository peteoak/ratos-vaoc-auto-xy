#!/usr/bin/env python3
"""AutoXY RC16 read-only exact installed source fingerprint for future installer.

Computes SHA256 of a fixed allowlist of Python sources under
/home/pi/auto_xy. No config text, camera URL, saved nozzle offsets, photos,
logs, G-code, private file contents or personal data are returned.

No downloads, no SSH, no Moonraker POST, no G-code, no printer motion,
no writes, no sudo. Source names are NOT proof of loaded Klipper extras;
pair this result with the existing Moonraker active-config preflight.
"""
import hashlib
import json
import os
from pathlib import Path
import stat
import sys

ROOT=Path('/home/pi/auto_xy')
SOURCES={
    'controller': ('klipper/auto_xy_gate.py', 'klipper/auto_xy_gate_rc16.py'),
    'handoff': ('klipper/auto_xy_ratos_handoff_rc16.py',),
    'camera_worker': ('vision/auto_xy_vision_worker.py',),
    'prepare_worker': ('workers/rc16_prepare_worker.py',),
    'detector': ('vision/auto_xy_detector.py',
                 'vision/auto_xy_detector_rc16.py'),
    'postprint_addon': ('klipper/auto_xy_postprint_rc16.py',),
}
MAX_FILES=16
MAX_SOURCE_BYTES=2*1024*1024


def examine(root, relative):
    """Never follow symlinks or read unexpected source paths."""
    path=root/relative
    try:
        relative_path=Path(relative)
        if relative_path.is_absolute() or '..' in relative_path.parts or '\\' in relative:
            return {'status':'INVALID_PATH'}
        # Whitelisted relative names only; all parent components verified.
        for parent in (root,*list(path.parents)[:-1]):
            if parent.is_symlink():
                return {'status':'SYMLINK_PATH'}
        info=path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            return {'status':'NOT_SAFE_REGULAR_SOURCE'}
        if not 0<info.st_size<=MAX_SOURCE_BYTES:
            return {'status':'EMPTY_OR_OVERSIZED_SOURCE'}
        hash=hashlib.sha256()
        fd=os.open(str(path),os.O_RDONLY|getattr(os,'O_NOFOLLOW',0))
        with os.fdopen(fd,'rb') as stream:
            before=os.fstat(stream.fileno())
            if (before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns)!=(
                    info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns):
                return {'status':'CHANGED_BEFORE_READ'}
            for chunk in iter(lambda:stream.read(65536),b''):
                hash.update(chunk)
            after=os.fstat(stream.fileno())
            if (before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns)!=(
                    after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns):
                return {'status':'CHANGED_WHILE_READING'}
        return {'status':'SOURCE_PRESENT','sha256':hash.hexdigest(),
                'bytes':info.st_size}
    except FileNotFoundError:
        return {'status':'NOT_PRESENT'}
    except (OSError,ValueError,UnicodeError) as exc:
        return {'status':'CANNOT_READ','error_type':type(exc).__name__}


def audit(root=ROOT):
    result={
        'tool':'RC16_EXACT_SOURCE_READ_ONLY_SITE_PROBE',
        'runtime_python_major_minor':'%d.%d'%sys.version_info[:2],
        'no_printer_changes':True,
        'not_an_installation':True,
        'klipper_sources_loaded_proven':False,
        'source_hashes_are_not_git_blob_hashes':True,
        'paths':{},
    }
    if root.is_symlink() or not root.is_dir():
        result['error']='AutoXY source root absent or symlinked'
        return result
    for kind,relatives in SOURCES.items():
        result['paths'][kind]={
            relative:examine(root,relative) for relative in relatives}
    return result


def main():
    print(json.dumps(audit(),sort_keys=True,indent=2))
    print('READ ONLY: no printer file, camera, G-code, offsets, configuration or firmware modified.')


if __name__=='__main__':
    main()
