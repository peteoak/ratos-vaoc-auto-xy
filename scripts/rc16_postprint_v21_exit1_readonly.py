#!/usr/bin/env python3
"""AutoXY RC16 v2.1: exact 2026-12-27 restart exit-1, READ-ONLY review.

The owner's v2.1 receipt recorded two sudo systemctl restart attempts
returning 1, neither with a proven new systemd service generation. A
subsequent Moonraker status reported ORIGINAL_RC16_IDLE_READY and no
postprint addon. This tool DOES NOT retry installation, restart Klipper,
send G-code, modify any source, read offsets or disclose private logs.

All service/journal commands are read-only. Journalctl entries may be
inaccessible to pi; the tool distinguishes zero visible entries from
no errors happening. No raw stderr, journal lines, camera data, unit
config paths or process IDs are included in the result.
"""
import argparse
from collections import Counter
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess

BACKUP_ROOT=Path('/home/pi/AutoXY_Postprint_RC16_Backups')
NAME=re.compile(r'^20\d{6}T\d{6}-[0-9a-f]{16}$')
MAX_RECEIPT=128*1024
MAX_JOURNAL=5*1024*1024
SAFE_PROPERTY_VALUES=re.compile(r'^[A-Za-z0-9_.-]{1,40}$')
STATUS_KEYS=(
    'ActiveState','SubState','Result','LoadState','UnitFileState','Type',
    'CanStart','CanStop','RefuseManualStart','RefuseManualStop',
    'NeedDaemonReload','ExecMainCode','ExecMainStatus',
)
PATTERNS={
    'manual_restart_refused':re.compile(
        r'(refus(?:e|ed|ing).{0,55}manual|manual.{0,55}refus)',re.I),
    'authorization_or_sudo_denied':re.compile(
        r'(not (?:allowed|permitted)|authentication (?:failed|failure)|'
        r'permission denied|sudoers|policy denied|a password is required)',re.I),
    'failed_to_start_or_stop':re.compile(
        r'((?:failed|failure|error).{0,70}(?:start|stop|restart|unit|job)|'
        r'(?:start|stop|restart).{0,70}(?:failed|failure|error))',re.I),
    'timeout':re.compile(r'(timed out|time.out|timeout)',re.I),
    'restart_requested':re.compile(r'\brestart\b',re.I),
    'start_or_stop_event':re.compile(r'\b(?:starting|started|stopping|stopped)\b',re.I),
}


def refuse(ok,code):
    if not ok:
        raise ValueError(code)


def bounded_read(p,maximum):
    info=p.lstat()
    refuse(stat.S_ISREG(info.st_mode) and info.st_nlink==1 and
           0<info.st_size<=maximum, 'UNTRUSTED_PRIVATE_RECEIPT')
    fd=os.open(str(p),os.O_RDONLY|getattr(os,'O_NOFOLLOW',0))
    with os.fdopen(fd,'rb') as stream:
        data=stream.read(maximum+1)
    refuse(len(data)<=maximum,'OVERSIZE_PRIVATE_RECEIPT')
    return data


def receipt_window(p):
    path=Path(p)
    refuse(path.name=='phase_receipt.json' and
           path.parent.parent==BACKUP_ROOT and
           NAME.fullmatch(path.parent.name) and
           not BACKUP_ROOT.is_symlink() and BACKUP_ROOT.is_dir() and
           path.parent.is_dir() and not path.parent.is_symlink(),
           'UNREVIEWED_PRIVATE_RECEIPT_PATH')
    raw=json.loads(bounded_read(path,MAX_RECEIPT).decode('utf8'))
    phases=raw.get('phases')
    refuse(isinstance(phases,list) and len(phases)<=70 and
           all(isinstance(x,dict) and isinstance(x.get('phase'),str)
               for x in phases),
           'INVALID_RECEIPT_PHASES')
    names=[x['phase'] for x in phases]
    expected=[
        'SOURCES_INSTALLED','SERVICE_START_REQUESTED','INSTALL_FAILED',
        'ORIGINAL_SOURCES_RESTORED','ORIGINAL_SERVICE_RESTART_REQUESTED',
        'ORIGINAL_RUNTIME_NOT_VERIFIED',
    ]
    refuse(all(n in names for n in expected) and
           names.index('SERVICE_START_REQUESTED')<
           names.index('INSTALL_FAILED')<
           names.index('ORIGINAL_SOURCES_RESTORED')<
           names.index('ORIGINAL_SERVICE_RESTART_REQUESTED')<
           names.index('ORIGINAL_RUNTIME_NOT_VERIFIED'),
           'WRONG_INCIDENT_OR_PHASE_ORDER')
    restored=next(x for x in phases
                  if x.get('phase')=='ORIGINAL_SOURCES_RESTORED')
    refuse(restored.get('source_state')=='ORIGINAL_HASHES_VERIFIED',
           'ORIGINAL_SOURCE_RESTORE_NOT_PROVEN')
    stamp=datetime.strptime(path.parent.name[:15],'%Y%m%dT%H%M%S')
    start=(stamp-timedelta(minutes=15)).strftime('%Y-%m-%d %H:%M:%S')
    end=(stamp+timedelta(minutes=15)).strftime('%Y-%m-%d %H:%M:%S')
    return {'original_sources_verified':True,
            'first_restart_attempt_logged':True,
            'original_restart_attempt_logged':True,
            'both_attempts_finished_before_runtime_checks':(
                'VERIFY_NEW_RUNTIME' not in names and
                'ORIGINAL_RUNTIME_CHECK_REQUESTED' not in names),
            'window_in_pi_local_clock':{'since':start,'until':end}}


def run_readonly(argv,seconds=12,max_bytes=8192):
    try:
        proc=subprocess.run(argv,stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,stderr=subprocess.PIPE,
            check=False,timeout=seconds)
        return {'code':proc.returncode,
                'text':proc.stdout[:max_bytes],
                'oversize':len(proc.stdout)>max_bytes,
                'error':proc.stderr[:1024]}
    except (OSError,subprocess.TimeoutExpired) as exc:
        return {'code':None,'text':b'','oversize':False,
                'error_type':type(exc).__name__}


def systemd_unit():
    ctl=shutil.which('systemctl')
    if not ctl:
        return {'status':'SYSTEMCTL_NOT_FOUND'}
    r=run_readonly([ctl,'show','klipper.service','--no-pager',
       '--property='+','.join(STATUS_KEYS)],seconds=8)
    values={}
    for line in r['text'].decode('utf8','replace').splitlines():
        key,sep,value=line.partition('=')
        if sep and key in STATUS_KEYS and SAFE_PROPERTY_VALUES.fullmatch(value):
            values[key]=value
    return {'query_return_code':r['code'],
            'current_properties':values,
            'service_is_active_running':(
                values.get('ActiveState')=='active' and
                values.get('SubState')=='running'),
            'old_klipper_restart_was_successful':'NOT_ESTABLISHED'}


def sudo_policy():
    sudo=shutil.which('sudo')
    ctl=shutil.which('systemctl')
    if not sudo or not ctl:
        return {'status':'SUDO_OR_SYSTEMCTL_NOT_FOUND'}
    # sudo -n -l checks policy. It never executes the restart command.
    r=run_readonly([sudo,'-n','-l',ctl,'restart','klipper'],
                   seconds=8,max_bytes=2048)
    # sudo -l can return zero even when a command will still require
    # interactive authentication. Report only benign NOPASSWD/PASSWD
    # marker presence, never the sudoers rules or output contents.
    listing=r.get('text',b'').upper()
    err=r.get('error',b'').lower()
    return {'policy_check_only':True,
            'exact_command_policy_return_code':r['code'],
            'listing_mentions_nopasswd':b'NOPASSWD:' in listing,
            'listing_mentions_passwd':b'PASSWD:' in listing,
            'policy_query_mentions_password_required':
                b'password is required' in err,
            'real_restart_was_invoked':False,
            'policy_proves_passwordless_restart':False,
            'policy_proves_restart_operational':False}


def journal_summary(window,kind):
    journal=shutil.which('journalctl')
    if not journal:
        return {'status':'JOURNALCTL_NOT_FOUND'}
    since=window['since']
    until=window['until']
    selector=('--unit=klipper.service' if kind=='klipper'
              else '--identifier=sudo')
    argv=[journal,selector,'--since='+since,'--until='+until,
          '--no-pager','--output=json','--lines=2500']
    r=run_readonly(argv,seconds=15,max_bytes=MAX_JOURNAL)
    if r['code'] is None:
        return {'status':'QUERY_FAILED_'+r.get('error_type','UNKNOWN')}
    counts=Counter()
    lines=r['text'].splitlines()
    parsed=0
    for line in lines:
        try:
            event=json.loads(line)
            message=event.get('MESSAGE','')
            if not isinstance(message,str):
                continue
            parsed+=1
            for name,pattern in PATTERNS.items():
                if pattern.search(message):
                    counts[name]+=1
        except (ValueError,TypeError):
            continue
    error=r.get('error',b'').lower()
    return {
        'status':'TRUNCATED' if r['oversize'] else
                  'NO_VISIBLE_ENTRIES' if parsed==0 else 'READ_ONLY_SCANNED',
        'journal_command_return_code':r['code'],
        'entries_visible_to_pi':parsed,
        'permission_error_indicated':(
            b'permission denied' in error or b'insufficient permissions' in error),
        'category_counts_only':dict(counts),
        'no_raw_messages_shared':True,
        'zero_entries_does_not_prove_no_service_errors':True,
    }


def audit(receipt):
    r=receipt_window(receipt)
    return {
        'tool':'RC16_POSTPRINT_V21_EXIT1_READ_ONLY_SITE_DIAG',
        'incident':r,
        'systemd':systemd_unit(),
        'sudo':sudo_policy(),
        'klipper_unit_journal':journal_summary(
            r['window_in_pi_local_clock'],'klipper'),
        'sudo_auth_journal':journal_summary(
            r['window_in_pi_local_clock'],'sudo'),
        'historical_exit_code':1,
        'historical_root_cause_proven':False,
        'restored_runtime_last_seen':'ORIGINAL_RC16_IDLE_READY',
        'postprint_last_seen_installed':False,
        'no_service_restart_sent':True,
        'no_gcode_or_motion_sent':True,
        'no_printer_files_or_offsets_modified':True,
    }


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--receipt',required=True)
    a=parser.parse_args(argv)
    try:
        print(json.dumps(audit(a.receipt),indent=2,sort_keys=True))
        return 0
    except Exception as exc:
        print(json.dumps({'status':'READ_ONLY_REFUSED',
              'reason_type':type(exc).__name__,
              'no_service_restart_sent':True,
              'no_printer_files_or_offsets_modified':True},indent=2))
        return 2


if __name__=='__main__':
    raise SystemExit(main())
