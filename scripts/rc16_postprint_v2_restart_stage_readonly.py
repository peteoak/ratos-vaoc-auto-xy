#!/usr/bin/env python3
"""Read-only, privacy-preserving RC16 postprint v2 failed-restart review.

This script does NOT execute restart/start/stop/reload, cannot write to
printer files, and sends no G-code, motor/camera command or Moonraker POST.

Read the private v2 receipt ONLY to classify installer phase boundaries;
inspect the exact 27-Dec-2026 06:00 local-time historical service journal
for coarse event categories. Never output journal lines, paths, G-code,
camera details, authentication values, private printer.cfg or saved offsets.

The captured v2 receipt did not preserve the underlying InstallerRefused
code. Consequently, the historical root cause CANNOT be proven solely by
this tool; journal keyword matches are advisory, not definite explanations.
"""
import argparse
from collections import Counter
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess

ROOT=Path('/home/pi/AutoXY_Postprint_RC16_Backups')
DATE='20261227'
WINDOW_START='2026-12-27 05:55:00'
WINDOW_END='2026-12-27 06:30:00'
MAX_RECEIPT=128*1024
MAX_JOURNAL=4*1024*1024
MAX_ENTRIES=2500
ALLOWED_PHASES=frozenset({
    'READ_ONLY_PREFLIGHT_PASS','BACKUP_COMPLETE',
    'SOURCE_INSTALL_IN_PROGRESS','SOURCES_INSTALLED',
    'SERVICE_START_REQUESTED','INSTALL_FAILED',
    'RESTORE_ORIGINAL_SOURCES_IN_PROGRESS','ORIGINAL_SOURCES_RESTORED',
    'ORIGINAL_SERVICE_RESTART_REQUESTED','ORIGINAL_RUNTIME_CHECK_REQUESTED',
    'ORIGINAL_RUNTIME_NOT_VERIFIED','ORIGINAL_RUNTIME_VERIFIED',
})
RULES={
    'unit_failed':re.compile(r'\b(?:failed|failure|exit.code|main process exited)\b',re.I),
    'stop_timeout':re.compile(r'\b(?:timed out|timeout|stop.s. job)\b',re.I),
    'unit_start_event':re.compile(r'\b(?:starting|started)\b',re.I),
    'unit_stop_event':re.compile(r'\b(?:stopping|stopped)\b',re.I),
    'unit_restart_event':re.compile(r'\brestart',re.I),
}
CHECK_KEYS=frozenset(('ActiveState','SubState','Result','ExecMainCode','ExecMainStatus'))
_SAFE_VALUE=re.compile(r'^[a-zA-Z0-9_.-]{1,42}$')


def _read_private_receipt(receipt_path):
    path=Path(receipt_path)
    if (path.name!='phase_receipt.json' or path.parent.parent!=ROOT or
            not path.parent.name.startswith(DATE+'T') or
            not ROOT.is_dir() or ROOT.is_symlink() or
            not path.parent.is_dir() or path.parent.is_symlink()):
        raise ValueError('UNREVIEWED_PRIVATE_RECEIPT_PATH')
    info=path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_size>MAX_RECEIPT:
        raise ValueError('UNTRUSTED_PRIVATE_RECEIPT_FILE')
    fd=os.open(str(path),os.O_RDONLY|getattr(os,'O_NOFOLLOW',0))
    with os.fdopen(fd,'rb') as stream:
        raw=stream.read(MAX_RECEIPT+1)
    if len(raw)>MAX_RECEIPT:
        raise ValueError('OVERSIZE_PRIVATE_RECEIPT')
    obj=json.loads(raw.decode('utf-8'))
    rows=obj.get('phases')
    if not isinstance(rows,list) or len(rows)>50:
        raise ValueError('INVALID_PHASE_SEQUENCE')
    phases=[r.get('phase') for r in rows if isinstance(r,dict)]
    if (len(phases)!=len(rows) or
            not set(phases).issubset(ALLOWED_PHASES)):
        raise ValueError('UNRECOGNISED_PHASE')
    expected=(
        'SOURCES_INSTALLED','SERVICE_START_REQUESTED','INSTALL_FAILED',
        'ORIGINAL_SOURCES_RESTORED','ORIGINAL_SERVICE_RESTART_REQUESTED',
        'ORIGINAL_RUNTIME_NOT_VERIFIED',
    )
    valid=all(x in phases for x in expected)
    first=phases.index('SERVICE_START_REQUESTED') if valid else -1
    fail=phases.index('INSTALL_FAILED') if valid else -1
    restored=phases.index('ORIGINAL_SOURCES_RESTORED') if valid else -1
    restart=phases.index('ORIGINAL_SERVICE_RESTART_REQUESTED') if valid else -1
    end=phases.index('ORIGINAL_RUNTIME_NOT_VERIFIED') if valid else -1
    confirmed=(valid and first<fail<restored<restart<end and
               'VERIFY_NEW_RUNTIME' not in phases and
               'ORIGINAL_RUNTIME_CHECK_REQUESTED' not in phases)
    source_restore=next(
        (r.get('source_state') for r in rows
         if r.get('phase')=='ORIGINAL_SOURCES_RESTORED'),None)
    return {
        'captured_restart_command_failed_both_attempts':bool(confirmed),
        'new_sources_verified_before_first_restart':(
            'SOURCES_INSTALLED' in phases),
        'original_sources_sha256_restored_in_receipt':(
            source_restore=='ORIGINAL_HASHES_VERIFIED'),
        'new_runtime_verification_was_reached':(
            'VERIFY_NEW_RUNTIME' in phases),
        'original_runtime_check_was_reached':(
            'ORIGINAL_RUNTIME_CHECK_REQUESTED' in phases),
        'historical_error_subtype_logged':False,
    }


def _command(command,timeout=9,cap=4096):
    try:
        result=subprocess.run(command,
             stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
             stderr=subprocess.PIPE,check=False,timeout=timeout)
        return {'return_code':result.returncode,
                'stdout':result.stdout[:cap],
                'truncated':len(result.stdout)>cap}
    except (OSError,subprocess.TimeoutExpired) as e:
        return {'error_type':type(e).__name__}


def _current_unit_status():
    ctl=shutil.which('systemctl')
    sudo=shutil.which('sudo')
    out={'systemctl_found':bool(ctl),'sudo_found':bool(sudo)}
    if ctl:
        r=_command([ctl,'show','klipper.service',
            '--no-pager','--property='+','.join(sorted(CHECK_KEYS))])
        out['show_query_return_code']=r.get('return_code')
        pairs={}
        for line in r.get('stdout',b'').decode('utf-8','replace').splitlines():
            key,eq,value=line.partition('=')
            if eq and key in CHECK_KEYS and _SAFE_VALUE.fullmatch(value):
                pairs[key]=value
        out['current_unit_properties']=pairs
    if ctl and sudo:
        r=_command([sudo,'-n','-l',ctl,'restart','klipper'])
        out['exact_restart_policy_query_return_code']=r.get('return_code')
        out['restart_actually_invoked']=False
    return out


def _historical_unit_events():
    ctl=shutil.which('journalctl')
    if not ctl:
        return {'status':'NO_JOURNALCTL_BINARY',
                'historical_root_cause_proven':False}
    cmd=[ctl,'--unit=klipper.service','--since='+WINDOW_START,
         '--until='+WINDOW_END,'--no-pager','--output=json',
         '--lines='+str(MAX_ENTRIES)]
    r=_command(cmd,timeout=15,cap=MAX_JOURNAL)
    if 'return_code' not in r:
        return {'status':'READ_FAILED_'+r.get('error_type','UNKNOWN'),
                'historical_root_cause_proven':False}
    counts=Counter()
    lines=r['stdout'].splitlines()
    for line in lines:
        try:
            event=json.loads(line)
            message=event.get('MESSAGE','')
            if not isinstance(message,str):
                continue
            for label,rule in RULES.items():
                if rule.search(message):counts[label]+=1
        except (ValueError,TypeError):
            continue
    return {
        'status':'SCANNED_PARTIAL' if r['truncated'] else 'SCANNED',
        'journal_command_return_code':r['return_code'],
        'parsed_entries':len(lines),
        'event_category_counts':dict(counts),
        'historical_root_cause_proven':False,
        'journal_window_in_pi_local_time':{
            'since':WINDOW_START,'until':WINDOW_END},
        'no_raw_journal_text_exposed':True,
    }


def audit(path):
    return {
        'tool':'RC16_POSTPRINT_V2_READ_ONLY_RESTART_STAGE_DIAG',
        'receipt':_read_private_receipt(path),
        'service_now':_current_unit_status(),
        'history':_historical_unit_events(),
        'no_printer_actions_sent':True,
        'no_files_or_saved_offsets_modified':True,
        'no_restart_executed':True,
        'historical_restart_exit_code_or_timeout': 'NOT_RECORDED_BY_V2',
        'interpretation':(
            'Phase sequence proves the first and second systemctl restart '
            'callbacks each failed before their respective runtime checks; '
            'the original files were SHA-restored. The original runtime '
            'can be ready later, as observed by the owner. Without the '
            'lost restart exception subtype, historical cause remains unknown.'
        ),
    }


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--receipt',required=True)
    args=parser.parse_args(argv)
    try:
        result=audit(args.receipt)
        print(json.dumps(result,indent=2,sort_keys=True))
        return 0
    except Exception as err:
        print(json.dumps({'status':'READ_ONLY_REFUSED',
                          'reason_type':type(err).__name__,
                          'no_restart_executed':True,
                          'no_printer_actions_sent':True},indent=2))
        return 2


if __name__=='__main__':
    raise SystemExit(main())
