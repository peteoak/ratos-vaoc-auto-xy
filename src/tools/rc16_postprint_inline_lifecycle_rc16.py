#!/usr/bin/env python3
"""RC16 supervised diagnostic: insert one protected command before native END_PRINT.

Generated file only, never edits owner G-code. Keeps exact original END_PRINT
and optional trailing Orca M73 in their original order. No completion wrapper,
no replaced RatOS end macro and no success-token command. Measurement and
cleanup are separate: expected diagnostic failure must return normally.
This source-only module sends NO printer commands or movement.
"""
import hashlib
import os
from pathlib import Path
import re
import secrets
import stat

# CRITICAL: The installed worker runs as "__main__" and imports this sealer
# before it has finished defining safe_path/Refuse. Importing
# rc16_prepare_worker here causes a second import of the same worker by name
# and a circular import. Bind to the FULLY-INITIALIZED __main__ worker ONLY
# when a postprint action is actually invoked, never at module import time.
import sys

Refuse = ValueError  # stable superclass caught by worker's ValueError handler
MARKER = b'; AutoXY v0.5 protected pre-Beacon two-phase start'
HEADER = re.compile(
    rb'^; processed by RatOS\.PostProcessor 1\.0\.0 .*\bidex\s*$', re.I)
HEADER_ANY = re.compile(rb'^; processed by RatOS\.PostProcessor\b',re.I)
safe_path = None
open_reader = None
lines = None
identity = None

def _bind_worker_io():
    global safe_path, open_reader, lines, identity
    if all(callable(x) for x in (safe_path,open_reader,lines,identity)):
        return
    main=sys.modules.get('__main__')
    if (main is not None and
            str(getattr(main,'__file__','')).endswith('rc16_prepare_worker.py')
            and all(callable(getattr(main,x,None)) for x in
                    ('safe_path','open_reader','lines','identity'))
            and getattr(main,'MARKER',None)==MARKER
            and getattr(main,'HEADER',None) is not None
            and main.HEADER.pattern==HEADER.pattern):
        mod=main
    else:
        # Direct offline test import only; the live worker always binds
        # the established safe I/O primitives from its own __main__ module.
        import rc16_prepare_worker as mod
    if (mod.MARKER!=MARKER or mod.HEADER.pattern!=HEADER.pattern or
            mod.HEADER_ANY.pattern!=HEADER_ANY.pattern):
        raise Refuse('Postprint worker protocol version mismatch')
    safe_path=mod.safe_path
    open_reader=mod.open_reader
    lines=mod.lines
    identity=mod.identity

COMMAND = b'AUTOXY_POSTPRINT_MEASURE'
BEGIN_COMMAND = b'AUTOXY_POSTPRINT_PRINTING_BEGAN'
TRAILER = re.compile(
    rb'^\s*END_PRINT\s*(?:;[^\r\n]*)?$', re.I)
HEADER_LINE = re.compile(rb'^\s*(?:;.*)?$', re.I)
PROTECTED_COMMANDS = (
    b'AUTOXY_PRINT_BEGIN', b'AUTOXY_PRINT_PREPARE',
    b'AUTOXY_PRINT_CALIBRATE', b'AUTOXY_PRINT_HOLD',
    b'AUTOXY_PRINT_CHECK', b'AUTOXY_PRINT_FINISH',
)
OTHER_END = re.compile(rb'^\s*END_PRINT(?:\s|$)', re.I)
# RatOS and Orca may append a single M73 progress update after END_PRINT.
# Accept ONLY bounded progress P0..100 with optional remaining time,
# and preserve it after native END_PRINT without modification. Any other
# executable trailing code remains a fail-closed refusal.
FINAL_M73 = re.compile(
    rb'^\s*M73\s+P(?:100|[1-9]?\d)'
    rb'(?:\s+R(?:0|[1-9]\d{0,5}))?'
    rb'\s*(?:;[^\r\n]*)?$', re.I)
UNTRUSTED = re.compile(rb'^\s*(?:AUTOXY_POSTPRINT_\w+|CANCEL_PRINT|'
                       rb'SDCARD_RESET_FILE|FIRMWARE_RESTART|RESTART)(?:\s|$)', re.I)
NONCE = re.compile(r'^[a-f0-9]{64}$')
MAX_SCAN_BYTES = 512 * 1024 * 1024
MAX_GCODE_LINES = 16_000_000


def _inventory(path):
    before_hash = hashlib.sha256()
    marker_count=0
    protected_commands={name:[] for name in PROTECTED_COMMANDS}
    valid_ends=[]
    code_end_index=None
    final_m73_index=None
    final_m73_line=None
    count=0
    total=0
    with open_reader(path) as stream:
        before=os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_size <= 0 \
                or before.st_size>MAX_SCAN_BYTES or identity(before)!=identity(path.stat()):
            raise Refuse('Invalid or changing generated protected print before postprint seal')
        for line in lines(stream):
            count+=1
            total+=len(line)
            if count>MAX_GCODE_LINES or total>MAX_SCAN_BYTES:
                raise Refuse('Postprint G-code exceeded bounded file scan')
            plain=line.rstrip(b'\r\n')
            if count==1 and not HEADER.fullmatch(plain):
                raise Refuse('Postprint seal requires fully RatOS-processed source')
            if count>1 and HEADER_ANY.match(plain):
                raise Refuse('Duplicate RatOS source header')
            if UNTRUSTED.match(plain):
                raise Refuse('Unsafe postprint control or cancellation in prepared source')
            if plain==MARKER:marker_count+=1
            token=plain.strip().split(None,1)[0].upper() if plain.strip() else b''
            if token in protected_commands:
                protected_commands[token].append(count)
            if OTHER_END.match(plain) and not TRAILER.fullmatch(plain):
                raise Refuse('Invalid or parameterized END_PRINT command')
            if TRAILER.fullmatch(plain):
                valid_ends.append(count)
            if valid_ends and count>valid_ends[0] and not HEADER_LINE.fullmatch(plain):
                if final_m73_index is not None or not FINAL_M73.fullmatch(plain):
                    raise Refuse('Unexpected executable G-code after END_PRINT')
                final_m73_index=count
                final_m73_line=line
            if not HEADER_LINE.fullmatch(plain):
                code_end_index=count
            before_hash.update(line)
        if identity(before)!=identity(os.fstat(stream.fileno())) \
                or identity(before)!=identity(path.stat()):
            raise Refuse('Prepared file changed while scanning postprint ending')
    if (marker_count!=1 or
            any(len(positions)!=1 for positions in protected_commands.values()) or
            [protected_commands[name][0] for name in PROTECTED_COMMANDS] !=
            sorted(protected_commands[name][0] for name in PROTECTED_COMMANDS)):
        raise Refuse('Postprint requires exactly six ordered protected RC16 start gate commands')
    if (len(valid_ends)!=1 or code_end_index not in
            (valid_ends[0],final_m73_index)):
        raise Refuse('Expected END_PRINT followed only by one optional progress M73')
    return (before_hash.hexdigest(),before,valid_ends[0],
            protected_commands[b'AUTOXY_PRINT_FINISH'][0],
            final_m73_index,final_m73_line)


def _rewrite_inline(path,before,end_line,finish_line,nonce):
    """Preserve ORIGINAL END_PRINT and any single allowed trailing M73.

    No substituted completion command, no alternate END_PRINT handler.
    Write a new unselected file atomically only after exact inode proof.
    """
    cmd=b'AUTOXY_POSTPRINT_MEASURE TOKEN='+nonce.encode('ascii')
    begin=BEGIN_COMMAND+b' TOKEN='+nonce.encode('ascii')
    partial=path.with_name('.'+path.name+'.inline-'+secrets.token_hex(8))
    digest=hashlib.sha256()
    num=0
    try:
        with open_reader(path) as stream:
            if identity(before)!=identity(os.fstat(stream.fileno())):
                raise Refuse('Original source changed before inline rewrite')
            with partial.open('xb') as output:
                os.chmod(partial,0o600)
                for line in lines(stream):
                    num+=1
                    if num==end_line:
                        if not TRAILER.fullmatch(line.rstrip(b'\r\n')):
                            raise Refuse('Native END_PRINT changed during rewrite')
                        nl=b'\r\n' if line.endswith(b'\r\n') else b'\n'
                        generated=cmd+nl
                        digest.update(generated)
                        output.write(generated)
                    digest.update(line)
                    output.write(line)
                    if num==finish_line:
                        if not line.strip().upper().startswith(b'AUTOXY_PRINT_FINISH '):
                            raise Refuse('Protected finish gate changed during rewrite')
                        nl=b'\r\n' if line.endswith(b'\r\n') else b'\n'
                        generated=begin+nl
                        digest.update(generated)
                        output.write(generated)
                output.flush()
                os.fsync(output.fileno())
            if num<end_line or identity(before)!=identity(os.fstat(stream.fileno())) \
                    or identity(before)!=identity(path.stat()):
                raise Refuse('Prepared file changed during inline rewrite')
        os.replace(partial,path)
    finally:
        partial.unlink(missing_ok=True)
    return digest.hexdigest()


def _check_final_inline(path,nonce,expected_sha):
    """Exact one command IMMEDIATELY BEFORE unchanged native END_PRINT."""
    last_code=None
    prev_code=None
    count=0
    ends=0
    expected=b'AUTOXY_POSTPRINT_MEASURE TOKEN='+nonce.encode('ascii')
    begin=BEGIN_COMMAND+b' TOKEN='+nonce.encode('ascii')
    begin_count=0
    begin_after_finish=False
    digest=hashlib.sha256()
    with open_reader(path) as stream:
        before=os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode):
            raise Refuse('Sealed file is not a regular file')
        for line in lines(stream):
            plain=line.rstrip(b'\r\n')
            digest.update(line)
            if plain.strip().startswith(BEGIN_COMMAND):
                if plain.strip()!=begin or begin_count or prev_code is None \
                        or not prev_code.upper().startswith(b'AUTOXY_PRINT_FINISH '):
                    raise Refuse('Untrusted authenticated post-start marker')
                begin_count+=1
                begin_after_finish=True
            if plain.strip().startswith(b'AUTOXY_POSTPRINT_MEASURE'):
                if plain.strip()!=expected:
                    raise Refuse('Unexpected or manipulated inline postprint command')
                count+=1
            if TRAILER.fullmatch(plain):
                ends+=1
                if prev_code!=expected:
                    raise Refuse('Native END_PRINT must immediately follow diagnostic command')
            if not HEADER_LINE.fullmatch(plain):
                prev_code=plain.strip()
                if TRAILER.fullmatch(plain):
                    last_code=b'END_PRINT'
                else:
                    last_code=prev_code
        if identity(before)!=identity(os.fstat(stream.fileno())) \
                or identity(before)!=identity(path.stat()):
            raise Refuse('Prepared output changed during inspection')
    if (digest.hexdigest()!=expected_sha or count!=1 or ends!=1 or
            begin_count!=1 or not begin_after_finish or
            last_code not in (b'END_PRINT',b'M73 P100') and
            not (last_code is not None and FINAL_M73.fullmatch(last_code))):
        raise Refuse('Prepared inline postprint ending is not trusted')
    return [before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns,before.st_ctime_ns]


def seal_postprint_terminal(root, stage_name, *, owner_armed):
    """Insert a one-shot DIAGNOSTIC immediately before original END_PRINT.

    Do not call this before the user has opted in, or after SD selected file.
    This is a low-priority worker action, not a release/print permission.
    """
    if owner_armed is not True:
        raise Refuse('Postprint requires owner one-use opt-in before processing')
    _bind_worker_io()
    path=safe_path(root,stage_name,generated=True)
    original_sha,before,end_line,finish_line,progress_index,progress_line=_inventory(path)
    nonce=secrets.token_hex(32)
    output_sha=_rewrite_inline(path,before,end_line,finish_line,nonce)
    fingerprint=_check_final_inline(path,nonce,output_sha)
    return {
        'status':'SEALED_NOT_AUTHORIZED',
        'stage_name':stage_name,
        'original_prepared_sha256':original_sha,
        'final_postprint_sha256':output_sha,
        'postprint_terminal_nonce':nonce,
        'print_start_marker_command':'AUTOXY_POSTPRINT_PRINTING_BEGAN',
        'postprint_wrapper_command':'AUTOXY_POSTPRINT_MEASURE',
        'verified_fingerprint':fingerprint,
        'native_end_print_preserved_verbatim':True,
        'print_or_motion_authorized':False,
        'offsets_or_commissioning_changed':False,
    }


def inspect_sealed_terminal(root, stage_name, *, nonce, expected_sha):
    """Read-only follow-up proof for coordinator before virtual SD accepts it."""
    _bind_worker_io()
    if not isinstance(nonce,str) or not NONCE.fullmatch(nonce):
        raise Refuse('Invalid one-use postprint terminal nonce')
    if not isinstance(expected_sha,str) or not NONCE.fullmatch(expected_sha):
        raise Refuse('Invalid expected SHA256 of protected G-code')
    path=safe_path(root,stage_name,generated=True)
    return {'status':'POSTPRINT_VERIFIED_NOT_AUTHORIZED',
            'stage_name':stage_name,
            'sha256':expected_sha,
            'fingerprint':_check_final_inline(path,nonce,expected_sha)}
