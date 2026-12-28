#!/usr/bin/env python3
"""RC16 lab: exact-source post-print terminal G-code sealing (NOT INSTALLED).

Transforms a freshly prepared, still-unselected RC16 protected print file:
  END_PRINT
becomes:
  AUTOXY_POSTPRINT_SUCCESS_END TOKEN=<random per-print nonce>

The corresponding Klipper command must invoke the existing RatOS END_PRINT in a
finally block. Native CANCEL_PRINT calls original END_PRINT, never this command;
thus no global END_PRINT hook is proof of successful completion. A future live
adapter must independently guard cancellation during the diagnostic itself.

This helper never executes G-code. Atomic file modification occurs ONLY in a
new, still-unselected AutoXY GENERATED FILE, not the user's original G-code,
configuration, saved offsets or printer camera settings. Not an installer.
"""
import hashlib
import os
from pathlib import Path
import re
import secrets
import stat

from rc16_prepare_worker import (
    Refuse, safe_path, open_reader, lines, identity, MARKER, HEADER, HEADER_ANY,
    GENERATED_FILE, MAX_LINE,
)

COMMAND = b'AUTOXY_POSTPRINT_SUCCESS_END'
TRAILER = re.compile(
    rb'^\s*END_PRINT\s*(?:;[^\r\n]*)?$', re.I)
HEADER_LINE = re.compile(rb'^\s*(?:;.*)?$', re.I)
PROTECTED_COMMANDS = (
    b'AUTOXY_PRINT_BEGIN', b'AUTOXY_PRINT_PREPARE',
    b'AUTOXY_PRINT_CALIBRATE', b'AUTOXY_PRINT_HOLD',
    b'AUTOXY_PRINT_CHECK', b'AUTOXY_PRINT_FINISH',
)
OTHER_END = re.compile(rb'^\s*END_PRINT(?:\s|$)', re.I)
# RatOS/Orca may append a final progress report AFTER END_PRINT. Allow
# exactly one bounded progress-only M73 command, and move it to just
# BEFORE the success wrapper. Never accept other terminal G-code.
FINAL_M73 = re.compile(
    rb'^\s*M73\s+P(?:100|[1-9]?\d)'
    rb'(?:\s+R(?:0|[1-9]\d{0,5}))?'
    rb'\s*(?:;[^\r\n]*)? = re.compile(rb'^\s*(?:AUTOXY_POSTPRINT_\w+|CANCEL_PRINT|'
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
                if (final_m73_index is not None or
                        not FINAL_M73.fullmatch(plain)):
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
    return before_hash.hexdigest(), before, valid_ends[0], final_m73_index, final_m73_line


def _rewrite(path, before, end_line, nonce, final_m73_index, final_m73_line):
    new_line=COMMAND+b' TOKEN='+nonce.encode('ascii')
    partial=path.with_name('.'+path.name+'.postprint-'+secrets.token_hex(8))
    digest=hashlib.sha256()
    num=0
    try:
        with open_reader(path) as stream:
            if identity(before)!=identity(os.fstat(stream.fileno())):
                raise Refuse('Original changed before postprint rewriter')
            with partial.open('xb') as output:
                os.chmod(partial, 0o600)
                for line in lines(stream):
                    num+=1
                    if num==end_line:
                        plain=line.rstrip(b'\r\n')
                        if not TRAILER.fullmatch(plain):
                            raise Refuse('Terminal END_PRINT changed during scan')
                        nl=b'\r\n' if line.endswith(b'\r\n') else b'\n'
                        line=new_line+nl
                    if num==end_line and final_m73_index is not None:
                        if (final_m73_line is None or
                                not FINAL_M73.fullmatch(
                                    final_m73_line.rstrip(b'\r\n'))):
                            raise Refuse('Invalid deferred terminal progress report')
                        # Progress belongs BEFORE the native end wrapper:
                        # no executable motion or progress may run afterward.
                        progress=final_m73_line
                        if not progress.endswith((b'\r',b'\n')):
                            progress+=b'\n'
                        digest.update(progress)
                        output.write(progress)
                    if num==final_m73_index:
                        if (final_m73_line is None or
                                line!=final_m73_line or
                                not FINAL_M73.fullmatch(line.rstrip(b'\r\n'))):
                            raise Refuse('Terminal progress changed during rewrite')
                        continue
                    digest.update(line)
                    output.write(line)
                output.flush()
                os.fsync(output.fileno())
            if num<end_line or identity(before)!=identity(os.fstat(stream.fileno())) \
                    or identity(before)!=identity(path.stat()):
                raise Refuse('Protected source changed during postprint transformation')
        # Every write is a NEW path until a verified atomic rename.
        # An unselected generated stage is the only file ever replaced.
        os.replace(partial,path)
    finally:
        partial.unlink(missing_ok=True)
    return digest.hexdigest()


def _check_final(path, nonce, expected_sha):
    num_wrappers=0
    native_ends=0
    code_last=None
    computed=hashlib.sha256()
    with open_reader(path) as stream:
        before=os.fstat(stream.fileno())
        for line in lines(stream):
            plain=line.rstrip(b'\r\n')
            computed.update(line)
            if plain.strip().startswith(COMMAND):
                if plain.strip()!=COMMAND+b' TOKEN='+nonce.encode('ascii'):
                    raise Refuse('Invalid postprint final success-token command')
                num_wrappers+=1
            if TRAILER.fullmatch(plain):
                native_ends+=1
            if not HEADER_LINE.fullmatch(plain):
                code_last=plain.strip()
        if identity(before)!=identity(os.fstat(stream.fileno())) \
                or identity(before)!=identity(path.stat()):
            raise Refuse('Postprint G-code changed during final verification')
    if (computed.hexdigest()!=expected_sha or num_wrappers!=1
            or native_ends or code_last!=COMMAND+b' TOKEN='+nonce.encode('ascii')):
        raise Refuse('Postprint generated-file terminal integrity verification failed')
    return [before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns,before.st_ctime_ns]


def seal_postprint_terminal(root, stage_name, *, owner_armed):
    """Seal ONE not-yet-active, protected generated RC16 G-code file.

    Do not call this before the user has opted in, or after SD selected file.
    This is a low-priority worker action, not a release/print permission.
    """
    if owner_armed is not True:
        raise Refuse('Postprint requires owner one-use opt-in before processing')
    path=safe_path(root,stage_name,generated=True)
    original_sha,before,end_line,progress_index,progress_line=_inventory(path)
    nonce=secrets.token_hex(32)
    output_sha=_rewrite(path,before,end_line,nonce,progress_index,progress_line)
    fingerprint=_check_final(path,nonce,output_sha)
    return {
        'status':'SEALED_NOT_AUTHORIZED',
        'stage_name':stage_name,
        'original_prepared_sha256':original_sha,
        'final_postprint_sha256':output_sha,
        'postprint_terminal_nonce':nonce,
        'postprint_wrapper_command':'AUTOXY_POSTPRINT_SUCCESS_END',
        'verified_fingerprint':fingerprint,
        'native_end_print_must_be_called':True,
        'print_or_motion_authorized':False,
        'offsets_or_commissioning_changed':False,
    }


def inspect_sealed_terminal(root, stage_name, *, nonce, expected_sha):
    """Read-only follow-up proof for coordinator before virtual SD accepts it."""
    if not isinstance(nonce,str) or not NONCE.fullmatch(nonce):
        raise Refuse('Invalid one-use postprint terminal nonce')
    if not isinstance(expected_sha,str) or not NONCE.fullmatch(expected_sha):
        raise Refuse('Invalid expected SHA256 of protected G-code')
    path=safe_path(root,stage_name,generated=True)
    return {'status':'POSTPRINT_VERIFIED_NOT_AUTHORIZED',
            'stage_name':stage_name,
            'sha256':expected_sha,
            'fingerprint':_check_final(path,nonce,expected_sha)}
, re.I)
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
                if (final_m73_index is not None or
                        not FINAL_M73.fullmatch(plain)):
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
    return before_hash.hexdigest(), before, valid_ends[0], final_m73_index, final_m73_line


def _rewrite(path, before, end_line, nonce, final_m73_index, final_m73_line):
    new_line=COMMAND+b' TOKEN='+nonce.encode('ascii')
    partial=path.with_name('.'+path.name+'.postprint-'+secrets.token_hex(8))
    digest=hashlib.sha256()
    num=0
    try:
        with open_reader(path) as stream:
            if identity(before)!=identity(os.fstat(stream.fileno())):
                raise Refuse('Original changed before postprint rewriter')
            with partial.open('xb') as output:
                os.chmod(partial, 0o600)
                for line in lines(stream):
                    num+=1
                    if num==end_line:
                        plain=line.rstrip(b'\r\n')
                        if not TRAILER.fullmatch(plain):
                            raise Refuse('Terminal END_PRINT changed during scan')
                        nl=b'\r\n' if line.endswith(b'\r\n') else b'\n'
                        line=new_line+nl
                    if num==end_line and final_m73_index is not None:
                        if (final_m73_line is None or
                                not FINAL_M73.fullmatch(
                                    final_m73_line.rstrip(b'\r\n'))):
                            raise Refuse('Invalid deferred terminal progress report')
                        # Progress belongs BEFORE the native end wrapper:
                        # no executable motion or progress may run afterward.
                        digest.update(final_m73_line)
                        output.write(final_m73_line)
                    if num==final_m73_index:
                        if (final_m73_line is None or
                                line!=final_m73_line or
                                not FINAL_M73.fullmatch(line.rstrip(b'\r\n'))):
                            raise Refuse('Terminal progress changed during rewrite')
                        continue
                    digest.update(line)
                    output.write(line)
                output.flush()
                os.fsync(output.fileno())
            if num<end_line or identity(before)!=identity(os.fstat(stream.fileno())) \
                    or identity(before)!=identity(path.stat()):
                raise Refuse('Protected source changed during postprint transformation')
        # Every write is a NEW path until a verified atomic rename.
        # An unselected generated stage is the only file ever replaced.
        os.replace(partial,path)
    finally:
        partial.unlink(missing_ok=True)
    return digest.hexdigest()


def _check_final(path, nonce, expected_sha):
    num_wrappers=0
    native_ends=0
    code_last=None
    computed=hashlib.sha256()
    with open_reader(path) as stream:
        before=os.fstat(stream.fileno())
        for line in lines(stream):
            plain=line.rstrip(b'\r\n')
            computed.update(line)
            if plain.strip().startswith(COMMAND):
                if plain.strip()!=COMMAND+b' TOKEN='+nonce.encode('ascii'):
                    raise Refuse('Invalid postprint final success-token command')
                num_wrappers+=1
            if TRAILER.fullmatch(plain):
                native_ends+=1
            if not HEADER_LINE.fullmatch(plain):
                code_last=plain.strip()
        if identity(before)!=identity(os.fstat(stream.fileno())) \
                or identity(before)!=identity(path.stat()):
            raise Refuse('Postprint G-code changed during final verification')
    if (computed.hexdigest()!=expected_sha or num_wrappers!=1
            or native_ends or code_last!=COMMAND+b' TOKEN='+nonce.encode('ascii')):
        raise Refuse('Postprint generated-file terminal integrity verification failed')
    return [before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns,before.st_ctime_ns]


def seal_postprint_terminal(root, stage_name, *, owner_armed):
    """Seal ONE not-yet-active, protected generated RC16 G-code file.

    Do not call this before the user has opted in, or after SD selected file.
    This is a low-priority worker action, not a release/print permission.
    """
    if owner_armed is not True:
        raise Refuse('Postprint requires owner one-use opt-in before processing')
    path=safe_path(root,stage_name,generated=True)
    original_sha,before,end_line,progress_index,progress_line=_inventory(path)
    nonce=secrets.token_hex(32)
    output_sha=_rewrite(path,before,end_line,nonce,progress_index,progress_line)
    fingerprint=_check_final(path,nonce,output_sha)
    return {
        'status':'SEALED_NOT_AUTHORIZED',
        'stage_name':stage_name,
        'original_prepared_sha256':original_sha,
        'final_postprint_sha256':output_sha,
        'postprint_terminal_nonce':nonce,
        'postprint_wrapper_command':'AUTOXY_POSTPRINT_SUCCESS_END',
        'verified_fingerprint':fingerprint,
        'native_end_print_must_be_called':True,
        'print_or_motion_authorized':False,
        'offsets_or_commissioning_changed':False,
    }


def inspect_sealed_terminal(root, stage_name, *, nonce, expected_sha):
    """Read-only follow-up proof for coordinator before virtual SD accepts it."""
    if not isinstance(nonce,str) or not NONCE.fullmatch(nonce):
        raise Refuse('Invalid one-use postprint terminal nonce')
    if not isinstance(expected_sha,str) or not NONCE.fullmatch(expected_sha):
        raise Refuse('Invalid expected SHA256 of protected G-code')
    path=safe_path(root,stage_name,generated=True)
    return {'status':'POSTPRINT_VERIFIED_NOT_AUTHORIZED',
            'stage_name':stage_name,
            'sha256':expected_sha,
            'fingerprint':_check_final(path,nonce,expected_sha)}
