#!/usr/bin/env python3
"""RC16 failed postprint install: READ-ONLY, bounded large/rotated log probe.

PR43 classified four small klippy logs with zero matches but SKIPPED two
>64 MB logs as OVERSIZE.  Those skipped files may contain 22 Dec evidence.
This follow-up samples or streams the larger *regular* files and accepts
gzip-rotated logs without exposing raw text, credentials, path names, camera
URLs, source code, G-code or offset values.

No sudo, journalctl action, Klipper command, service restart, POST, file write,
camera read, motor, heater or saved-offset change.
"""
import argparse
import collections
import gzip
import zlib
import json
import os
from pathlib import Path
import re
import stat
import time

ROOT=Path('/home/pi/printer_data/logs')
MAX_ITEMS=12
MAX_PHYSICAL_SIZE=768*1024*1024
MAX_UNCOMPRESSED_STREAM=256*1024*1024
MAX_DECOMPRESSED_STREAM=64*1024*1024
MAX_LINE_BYTES=16384
SCAN_TIME_LIMIT=12.0
PATTERNS={
    'klipper_python_exception':re.compile(
        rb'\b(?:AttributeError|TypeError|NameError|ValueError|KeyError|'
        rb'RuntimeError|ImportError|ModuleNotFoundError|SyntaxError|'
        rb'IndentationError|FileNotFoundError)\b',re.I),
    'klipper_module_load':re.compile(
        rb'(?:auto_xy_postprint_rc16|Unable to load module|No module named|'
        rb'error loading module|Error loading template|Unknown config section)',re.I),
    'gcode_register_collision':re.compile(
        rb'(?:already registered|gcode command .*already|duplicate command|'
        rb'cannot register|command .* already exists)',re.I),
    'traceback_marker':re.compile(rb'(?:Traceback \(most recent call last\)|'
                                  rb'Internal error on command|Unhandled exception)',re.I),
    'klipper_service_error':re.compile(
        rb'(?:Failed to start Klipper|Main process exited|'
        rb'Failed with result|klippy:shutdown|Printer is shutdown)',re.I),
}
DATE=re.compile(rb'(?:2026[-/]12[-/]22|22[-/]Dec[-/]2026)',re.I)
SIGNATURES={
    'postprint_addon':b'auto_xy_postprint_rc16',
    'postprint_worker':b'rc16_postprint_terminal_lab',
    'protected_handoff':b'auto_xy_ratos_handoff_rc16',
    'printer_cfg':b'printer.cfg',
}
VALID_SUFFIX=re.compile(r'^klippy\.log(?:[\w.\-]{0,80})?$')


def _dir_valid(root):
    if root.is_symlink() or not root.is_dir():
        return False
    return True


def _safe_source(path):
    try:
        for component in (path,*list(path.parents)[:-1]):
            if component.is_symlink():
                return None,'LINKED_FILE'
        obj=path.lstat()
        if not stat.S_ISREG(obj.st_mode) or obj.st_nlink!=1:
            return None,'UNSAFE_FILE_TYPE'
        if obj.st_size<0 or obj.st_size>MAX_PHYSICAL_SIZE:
            return None,'FILE_TOO_LARGE_FOR_BOUNDED_SCAN'
        fd=os.open(str(path),os.O_RDONLY|getattr(os,'O_NOFOLLOW',0))
        fh=os.fdopen(fd,'rb')
        initial=os.fstat(fh.fileno())
        if (initial.st_dev,initial.st_ino)!=(obj.st_dev,obj.st_ino):
            fh.close()
            return None,'FILE_CHANGED_WHILE_OPENING'
        return (fh,initial),None
    except (FileNotFoundError,OSError,ValueError):
        return None,'NOT_READABLE'


def _classify_line(line,counts,mentions):
    for key,expr in PATTERNS.items():
        if expr.search(line):counts[key]+=1
    if DATE.search(line):counts['date_2026_12_22_markers']+=1
    for key,ident in SIGNATURES.items():
        if ident in line:mentions[key]+=1


def inspect(path):
    """Decode only in the Pi's memory; emit category counts, never log text."""
    state,error=_safe_source(path)
    if state is None:
        return {'status':error}
    fh,initial=state
    counts=collections.Counter()
    mentions=collections.Counter()
    scanned=0
    start=time.monotonic()
    partial=False
    gzip_file=False
    try:
        header=fh.read(2)
        fh.seek(0)
        gzip_file=(header==b'\x1f\x8b')
        limit=MAX_DECOMPRESSED_STREAM if gzip_file else MAX_UNCOMPRESSED_STREAM
        if not gzip_file and initial.st_size>limit:
            # Read the most recent bounded tail. Mark explicitly partial;
            # never treat no error categories as proof that there were none.
            fh.seek(initial.st_size-limit)
            fh.readline(MAX_LINE_BYTES)
            partial=True
        reader=gzip.GzipFile(fileobj=fh) if gzip_file else fh
        while scanned<limit:
            if time.monotonic()-start>SCAN_TIME_LIMIT:
                partial=True
                break
            line=reader.readline(min(MAX_LINE_BYTES,limit-scanned))
            if not line:break
            scanned+=len(line)
            _classify_line(line,counts,mentions)
        if scanned>=limit:
            partial=True
        fin=os.fstat(fh.fileno())
        changed=(initial.st_dev,initial.st_ino,initial.st_size,
                 initial.st_mtime_ns)!=(fin.st_dev,fin.st_ino,fin.st_size,
                                       fin.st_mtime_ns)
        if changed:
            return {'status':'FILE_CHANGED_DURING_READ'}
        return {
            'status':'SCANNED_PARTIAL' if partial else 'SCANNED',
            'format':'gzip' if gzip_file else 'plain',
            'compressed_or_plain_file_bytes':initial.st_size,
            'scanned_decompressed_bytes':scanned,
            'time_limit_reached':time.monotonic()-start>=SCAN_TIME_LIMIT,
            'classification_counts':dict(sorted(counts.items())),
            'source_name_mentions':dict(sorted(mentions.items())),
            'historical_root_cause_proven':False,
        }
    except (OSError,EOFError,zlib.error) as exc:
        return {'status':'UNREADABLE_ARCHIVED_LOG',
                'error_type':type(exc).__name__}
    finally:
        fh.close()


def audit(root=ROOT):
    results={
        'tool':'RC16_POSTPRINT_BOUNDED_LARGE_LOG_REVIEW',
        'original_printer_recovery_previously_verified':True,
        'beta_installer_must_not_be_retried':True,
        'service_was_not_restarted':True,
        'gcode_sent':False,
        'printer_config_modified':False,
        'saved_offsets_modified':False,
        'no_log_contents_or_secrets_emitted':True,
        'cause_of_2026_12_22_install_error_still_unproven':True,
        'files':[],
    }
    if not _dir_valid(root):
        results['log_directory']='UNAVAILABLE_OR_LINKED'
        return results
    paths=sorted(
        [p for p in root.iterdir() if VALID_SUFFIX.fullmatch(p.name)],
        key=lambda p:p.name)
    if len(paths)>MAX_ITEMS:
        # Do not silently imply complete coverage if many rotations.
        results['files_omitted_due_to_limit']=len(paths)-MAX_ITEMS
        paths=paths[-MAX_ITEMS:]
    for index,path in enumerate(paths,1):
        results['files'].append({'log_index':index,**inspect(path)})
    return results


if __name__=='__main__':
    print(json.dumps(audit(),indent=2,sort_keys=True))
