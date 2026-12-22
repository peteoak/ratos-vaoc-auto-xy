#!/usr/bin/env python3
"""READ-ONLY forensic check after RC16 postprint installer + rollback failure.

Does NOT change any printer file, Klipper state, offsets, photos, G-code,
heaters, motors or backups. Verifies each recorded receipt entry and backup
by SHA256 without displaying file contents or credentials. Detects whether
the original source is intact, a new source remains, or the state is mixed.
This is NOT an installer or an automatic rollback command.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
from urllib.request import urlopen

BACKUP_ROOT=Path('/home/pi/AutoXY_Postprint_RC16_Backups')
AUTO_ROOT=Path('/home/pi/auto_xy')
CONF_ROOT=Path('/home/pi/printer_data/config')
EXTRA_ROOT=Path('/home/pi/klipper/klippy/extras')
MAX_BYTES=4*1024*1024
SOURCE_SHA='33b4c4c14f64530f25dbfaedc87514f6791a4c3b'
ALLOWED={
    'klipper/auto_xy_ratos_handoff_rc16.py',
    'workers/rc16_prepare_worker.py',
    'workers/rc16_postprint_terminal_lab.py',
    'klipper/auto_xy_postprint_rc16.py',
    'klipper/auto_xy_postprint_rc16_supervised.py',
    'klipper/auto_xy_postprint_end_origin_rc16_lab.py',
    'klipper/auto_xy_postprint_cancel_interceptor_rc16_lab.py',
    'klipper/auto_xy_postprint_measure_rc16_lab.py',
    'klipper/auto_xy_postprint_supervised_rc16_lab.py',
    'config/auto_xy_postprint_rc16.cfg',
    'config/printer.cfg',
}
EXPECTED_LINK=EXTRA_ROOT/'auto_xy_postprint_rc16.py'
EXPECTED_LINK_TARGET=str(AUTO_ROOT/'klipper/auto_xy_postprint_rc16.py')


class AuditRefuse(ValueError):
    pass


def need(value,message):
    if not value:
        raise AuditRefuse(message)


def _regular_sha(path):
    """Return presence + SHA; do not follow links or expose private content."""
    try:
        for parent in (path,*list(path.parents)[:-1]):
            if parent.is_symlink():
                return {'kind':'SYMLINK_OR_LINKED_PARENT'}
        info=path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1:
            return {'kind':'UNSAFE_SOURCE_TYPE'}
        if info.st_size>MAX_BYTES or info.st_size<0:
            return {'kind':'UNSAFE_SOURCE_SIZE'}
        checksum=hashlib.sha256()
        with path.open('rb') as fh:
            first=os.fstat(fh.fileno())
            while True:
                data=fh.read(131072)
                if not data:break
                checksum.update(data)
            last=os.fstat(fh.fileno())
        if (first.st_dev,first.st_ino,first.st_size,first.st_mtime_ns)!=(
                last.st_dev,last.st_ino,last.st_size,last.st_mtime_ns):
            return {'kind':'CHANGED_WHILE_READING'}
        return {'kind':'FILE','sha256':checksum.hexdigest(),
                'bytes':info.st_size}
    except FileNotFoundError:
        return {'kind':'MISSING'}
    except (OSError,ValueError) as exc:
        return {'kind':'CANNOT_READ','type':type(exc).__name__}


def _expected_destination(alias):
    if alias.startswith('config/'):
        return CONF_ROOT/alias.split('/',1)[1]
    return AUTO_ROOT/alias


def _read_receipt(path):
    need(path.name=='receipt.json','Provide actual receipt.json path')
    need(path.parent.parent==BACKUP_ROOT,
         'Receipt must be directly inside the known private backup root')
    data=_regular_sha(path)
    need(data.get('kind')=='FILE' and data['bytes']<=MAX_BYTES,
         'Receipt itself cannot be read safely')
    receipt=json.loads(path.read_text(encoding='utf-8'))
    need(isinstance(receipt,dict) and
         receipt.get('format')=='rc16-supervised-postprint-v1',
         'Unknown installer receipt format')
    need(receipt.get('source_rev')==SOURCE_SHA,
         'Different release source revision in receipt')
    entries=receipt.get('files')
    need(isinstance(entries,list) and len(entries)==12,
         'Unexpected receipt file count')
    aliases=[]
    links=0
    for entry in entries:
        need(isinstance(entry,dict),'Invalid installer entry')
        if entry.get('kind')=='symlink':
            links+=1
            need(entry.get('dest')==str(EXPECTED_LINK)
                 and entry.get('link_target')==EXPECTED_LINK_TARGET
                 and entry.get('existed') is False,
                 'Unexpected symlink target in receipt')
            continue
        alias=entry.get('source_alias')
        need(alias in ALLOWED and
             entry.get('dest')==str(_expected_destination(alias)),
             'Untrusted destination in receipt')
        aliases.append(alias)
        need(entry.get('existed') in (True,False),
             'Unknown original-file provenance')
        need(isinstance(entry.get('after_sha256'),str)
             and len(entry['after_sha256'])==64,
             'Invalid recorded installed-source SHA')
        if entry['existed']:
            need(isinstance(entry.get('before_sha256'),str)
                 and len(entry['before_sha256'])==64
                 and isinstance(entry.get('backup_name'),str)
                 and entry['backup_name'].startswith('original_')
                 and '/' not in entry['backup_name']
                 and '\\' not in entry['backup_name'],
                 'Invalid original backup record')
    need(set(aliases)==ALLOWED and links==1,
         'Receipt incomplete, duplicated, or unexpected paths')
    return receipt


def _state_of_file(entry,backup_dir):
    path=Path(entry['dest'])
    now=_regular_sha(path)
    original=_regular_sha(backup_dir/entry['backup_name']) if entry['existed'] else {'kind':'NOT_APPLICABLE'}
    if entry['existed'] and (
        original.get('kind')!='FILE' or
        original.get('sha256')!=entry['before_sha256']):
        backup_status='BACKUP_MISSING_OR_MISMATCHED'
    else:
        backup_status='BACKUP_MATCHES' if entry['existed'] else 'NEW_FILE_NO_ORIGINAL'
    if now.get('kind')=='MISSING':
        status='NEW_FILE_ABSENT' if not entry['existed'] else 'ORIGINAL_FILE_MISSING'
    elif now.get('kind')!='FILE':
        status=now['kind']
    elif entry['existed'] and now['sha256']==entry['before_sha256']:
        status='ORIGINAL_RESTORED'
    elif now['sha256']==entry['after_sha256']:
        status='BETA_VERSION_PRESENT'
    else:
        status='UNEXPECTED_FILE_CONTENT'
    return {'file':entry['source_alias'],
            'state':status,'backup':backup_status,
            'bytes':now.get('bytes')}


def _symlink_state(entry):
    path=Path(entry['dest'])
    if path.is_symlink():
        state=('BETA_LINK_PRESENT' if os.readlink(path)==entry['link_target']
               else 'UNEXPECTED_SYMLINK')
    elif path.exists():
        state='UNEXPECTED_NONLINK'
    else:
        state='BETA_LINK_ABSENT'
    return {'file':'klipper_extra/postprint_symlink','state':state}


def _klipper_health():
    """Loopback GET only, no printer command, never raises to caller."""
    result={'moonraker':'UNAVAILABLE'}
    try:
        with urlopen('http://127.0.0.1:7125/printer/info',timeout=3) as reply:
            raw=reply.read(200000)
        report=json.loads(raw).get('result',{})
        state=report.get('state')
        result={'moonraker':'REACHABLE',
                'klipper_state':str(state)[:50] if state else 'UNKNOWN'}
        # No messages/log excerpts: they may include private printer data.
    except Exception as exc:
        result={'moonraker':'UNAVAILABLE','error_type':type(exc).__name__}
    return result


def audit(receipt_path):
    path=Path(receipt_path)
    receipt=_read_receipt(path)
    lines=[]
    for entry in receipt['files']:
        if entry.get('kind')=='symlink':
            lines.append(_symlink_state(entry))
        else:
            lines.append(_state_of_file(entry,path.parent))
    unexpected=[item for item in lines if item['state'] not in (
        'ORIGINAL_RESTORED','NEW_FILE_ABSENT',
        'BETA_VERSION_PRESENT','BETA_LINK_PRESENT','BETA_LINK_ABSENT')]
    backup_bad=[item for item in lines if item.get('backup')==
                'BACKUP_MISSING_OR_MISMATCHED']
    states=[item['state'] for item in lines]
    old_only=all(state in ('ORIGINAL_RESTORED','NEW_FILE_ABSENT',
                           'BETA_LINK_ABSENT') for state in states)
    new_only=all(state in ('ORIGINAL_RESTORED','BETA_VERSION_PRESENT',
                           'BETA_LINK_PRESENT') for state in states)
    stage='ORIGINALS_RESTORED' if old_only else (
        'BETA_FILES_PRESENT' if new_only else 'MIXED_OR_PARTIAL_INSTALL')
    if unexpected or backup_bad:stage='MANUAL_REVIEW_REQUIRED'
    return {
        'tool':'RC16_FAILED_POSTPRINT_INSTALL_READ_ONLY_AUDIT',
        'receipt_created_at':receipt['created_at'],
        'receipt_claimed_installed':receipt.get('installed'),
        'overall_state':stage,
        'safe_to_print_from_this_audit':False,
        'needs_original_restore_check':not old_only,
        'all_backup_records_valid':not backup_bad,
        'unexpected_file_count':len(unexpected),
        'files':lines,
        'printer':_klipper_health(),
        'changes_made_to_printer':False,
        'gcode_sent':False,
        'saved_nozzle_offsets_read_or_changed':False,
        'next_action':'Review receipts and actual state before restoring or reinstalling',
    }


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--receipt',required=True)
    args=parser.parse_args()
    try:
        print(json.dumps(audit(args.receipt),indent=2,sort_keys=True))
        return 0
    except (AuditRefuse,OSError,ValueError,KeyError) as exc:
        print(json.dumps({'status':'AUDIT_REFUSED',
                          'reason':str(exc)[:190]},
                         sort_keys=True))
        return 2


if __name__=='__main__':
    raise SystemExit(main())
