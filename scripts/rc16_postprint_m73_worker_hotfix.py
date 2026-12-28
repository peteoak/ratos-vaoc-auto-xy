#!/usr/bin/env python3
"""AutoXY RC16 v2.3: bounded supervised M73 terminal-worker HOTFIX.

ONLY touches the independently launched low-priority postprint FILE worker
module at /home/pi/auto_xy/workers/rc16_postprint_terminal_lab.py.
It does NOT restart Klipper, edit printer.cfg, trigger camera/nozzle motion,
touch saved offsets or bypass the original protected print handoff.

Operator owns no-new-prints maintenance window. The latest live postprint
was ARMED; disarm NEXT using AUTO_XY_POSTPRINT_NEXT_OFF before install.
A read-only Moonraker status gate checks protected idle state, no VAOC,
no active job, one-shot next OFF and cancellation guard healthy.
The old and new complete code bytes are Git-blob pinned; candidate download
comes from one immutable exact GitHub commit and is hash checked.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat
from urllib.request import urlopen
from urllib.parse import quote

OLD_BLOB='1f0b36319d5dea4695f4b1789f481b1363bee6a8'
NEW_BLOB='383f8c897e12dfc9ed5645007bfe99bd64293913'
SOURCE_REV='128deaaca7421edcd99a20129a19d34ba66fcf82'
SOURCE_URL=('https://raw.githubusercontent.com/peteoak/'
            'ratos-vaoc-auto-xy/'+SOURCE_REV+
            '/src/tools/rc16_postprint_terminal_m73_rc16.py')
TARGET=Path('/home/pi/auto_xy/workers/rc16_postprint_terminal_lab.py')
BACKUP_ROOT=Path('/home/pi/AutoXY_Postprint_RC16_Backups')
MOONRAKER='http://127.0.0.1:7125'
MAX=512*1024

class Refused(ValueError):
    pass

def need(condition,reason):
    if not condition: raise Refused(reason)

def blob(data):
    return hashlib.sha1(b'blob '+str(len(data)).encode('ascii')+
                        b'\0'+data).hexdigest()

def sha(data):
    return hashlib.sha256(data).hexdigest()

def read_file(path):
    need(not path.is_symlink(),'SYMLINKED_SOURCE_REFUSED')
    before=path.lstat()
    need(stat.S_ISREG(before.st_mode) and before.st_nlink==1 and
         0<before.st_size<=MAX and before.st_uid==os.getuid(),
         'UNKNOWN_OWNER_OR_FILE_TYPE')
    fd=os.open(str(path),os.O_RDONLY|getattr(os,'O_NOFOLLOW',0))
    with os.fdopen(fd,'rb') as f:
        data=f.read(MAX+1)
    need(len(data)<=MAX and len(data)>0,'INVALID_SOURCE_SIZE')
    return data,stat.S_IMODE(before.st_mode)

def check_root():
    need(TARGET.parent.is_dir() and not TARGET.parent.is_symlink(),
         'UNKNOWN_WORKER_DIRECTORY')
    need(BACKUP_ROOT.is_dir() and not BACKUP_ROOT.is_symlink(),
         'UNKNOWN_PRIVATE_BACKUP_ROOT')

def get_json(url):
    with urlopen(url,timeout=8) as r:
        data=r.read(2*1024*1024+1)
    need(len(data)<=2*1024*1024,'STATUS_RESPONSE_OVERSIZE')
    return json.loads(data)

def status():
    """No status shortcut can authorize a print or bypass a guard."""
    info=get_json(MOONRAKER+'/printer/info')['result']
    need(info.get('state')=='ready','KLIPPER_NOT_READY')
    names=('configfile','print_stats','virtual_sdcard',
           'gcode_macro _VAOC','auto_xy_ratos_handoff_rc16',
           'save_variables')
    query='&'.join(quote(x,safe='') for x in names)
    obj=get_json(MOONRAKER+'/printer/objects/query?'+query)['result']['status']
    cfg=obj.get('configfile',{}).get('config',{})
    need(isinstance(cfg,dict) and
         'auto_xy_gate' in cfg and
         'auto_xy_ratos_handoff_rc16' in cfg and
         'gcode_macro END_PRINT' in cfg and
         'gcode_macro AUTO_XY_POSTPRINT_NEXT_ON' in cfg and
         'gcode_macro AUTO_XY_POSTPRINT_NEXT_OFF' in cfg and
         'gcode_macro AUTO_XY_POSTPRINT_STATUS' in cfg and
         'auto_xy_postprint_rc16' in cfg,
         'PROTECTED_CONFIG_EXTENSION_NOT_LOADED')
    print_stats=obj.get('print_stats',{})
    sd=obj.get('virtual_sdcard',{})
    vaoc=obj.get('gcode_macro _VAOC',{})
    handoff=obj.get('auto_xy_ratos_handoff_rc16',{})
    stored=obj.get('save_variables',{}).get('variables')
    need(isinstance(stored,dict),'SAVED_VARIABLES_STATUS_UNKNOWN')
    for marker in ('auto_xy_v2_fault','auto_xy_v2_in_progress'):
        need(stored.get(marker) in (None,False,0,'0'),
             'UNRESOLVED_SAVED_AUTOXY_FAULT_OR_PROGRESS')
    need(print_stats.get('state') in
         ('standby','complete','cancelled','error'),
         'PRINT_JOB_ACTIVE_OR_UNKNOWN')
    need(sd.get('is_active') is False,'VIRTUAL_SD_JOB_ACTIVE_OR_UNKNOWN')
    need(vaoc.get('is_started') is False,'NATIVE_VAOC_ACTIVE_OR_UNKNOWN')
    need(handoff.get('enabled') is True and
         handoff.get('armed') is True and
         handoff.get('sd_api_guarded') is True and
         handoff.get('resume_api_guarded') is True and
         handoff.get('busy') is False,
         'PROTECTED_HANDOFF_NOT_IDLE_OR_UNGUARDED')
    post=get_json(MOONRAKER+'/printer/objects/query?auto_xy_postprint_rc16'
                  )['result']['status'].get('auto_xy_postprint_rc16',{})
    need(post.get('enabled') is True and
         post.get('hook_installed') is True and
         post.get('ready_phase')=='HANDLERS_ARMED' and
         post.get('cancel_entry_guard_healthy') is True and
         post.get('next_print_armed') is False and
         post.get('active_postprint_session') is False and
         post.get('owner_mechanical_clearance_ack') is False,
         'POSTPRINT_NOT_DISARMED_OR_GUARDED')
    return {'status':'IDLE_POSTPRINT_DISARMED_GUARDS_VERIFIED',
            'print_authorized':False,'motion_authorized':False}

def candidate():
    with urlopen(SOURCE_URL,timeout=15) as response:
        new=response.read(MAX+1)
    need(0<len(new)<=MAX and blob(new)==NEW_BLOB,
         'REMOTE_CANDIDATE_BLOB_MISMATCH')
    return new

def fsync_dir(path):
    fd=os.open(str(path),os.O_RDONLY|getattr(os,'O_DIRECTORY',0))
    try:os.fsync(fd)
    finally:os.close(fd)

def write_atomic(path,data,mode):
    need(not path.is_symlink(),'SYMLINKED_TARGET_REFUSED')
    part=path.with_name('.'+path.name+'.m73-'+secrets.token_hex(8))
    fd=os.open(str(part),os.O_WRONLY|os.O_CREAT|os.O_EXCL|
               getattr(os,'O_NOFOLLOW',0),mode)
    try:
        with os.fdopen(fd,'wb') as output:
            os.fchmod(output.fileno(),mode)
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        os.replace(str(part),str(path))
        fsync_dir(path.parent)
    finally:
        if part.exists():part.unlink()

def private_dir():
    BACKUP_ROOT.mkdir(mode=0o700,parents=False,exist_ok=True)
    need(not BACKUP_ROOT.is_symlink() and BACKUP_ROOT.is_dir(),
         'INVALID_PRIVATE_BACKUP_ROOT')
    folder=BACKUP_ROOT/('m73-worker-'+datetime.now(timezone.utc).strftime(
        '%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(6))
    folder.mkdir(mode=0o700)
    os.chmod(folder,0o700)
    fsync_dir(BACKUP_ROOT)
    return folder

def check():
    check_root()
    current,mode=read_file(TARGET)
    seen=blob(current)
    need(seen in (OLD_BLOB,NEW_BLOB),'UNRECOGNISED_INSTALLED_WORKER')
    runtime=status()
    return {'status':'READY_FOR_M73_WORKER_PATCH' if seen==OLD_BLOB else
             'M73_WORKER_PATCH_ALREADY_PRESENT',
            'source_state':'OLD_PINNED' if seen==OLD_BLOB else
                           'NEW_PINNED','changes_made':False,
            'klipper_restart_required':False,
            'runtime':runtime['status']}

def install():
    result=check()
    need(result['source_state']=='OLD_PINNED','WORKER_ALREADY_PATCHED')
    payload=candidate()
    original,mode=read_file(TARGET)
    need(blob(original)==OLD_BLOB,'SOURCE_CHANGED_AFTER_PREFLIGHT')
    folder=private_dir()
    write_atomic(folder/'original_worker.py',original,0o600)
    need(blob(read_file(folder/'original_worker.py')[0])==OLD_BLOB,
         'BACKUP_VERIFICATION_FAILED')
    receipt={'schema':'rc16-m73-worker-hotfix-v1',
             'old_blob':OLD_BLOB,'new_blob':NEW_BLOB,
             'old_sha256':sha(original),'new_sha256':sha(payload),
             'source_mode':mode,'phase':'BACKUP_COMPLETE'}
    write_atomic(folder/'receipt.json',
                 json.dumps(receipt,sort_keys=True).encode(),0o600)
    try:
        # The operator prevents external print starts during this short
        # window; the second runtime gate catches known active states.
        status()
        need(blob(read_file(TARGET)[0])==OLD_BLOB,
             'SOURCE_CHANGED_BEFORE_COMMIT')
        write_atomic(TARGET,payload,mode)
        need(blob(read_file(TARGET)[0])==NEW_BLOB,
             'POST_INSTALL_BLOB_MISMATCH')
    except Exception:
        now,_=read_file(TARGET)
        if blob(now) in (OLD_BLOB,NEW_BLOB):
            write_atomic(TARGET,original,mode)
        else:
            raise Refused('UNEXPECTED_FILE_CHANGE_MANUAL_RECOVERY_REQUIRED')
        raise
    receipt['phase']='WORKER_PATCHED'
    write_atomic(folder/'receipt.json',
                 json.dumps(receipt,sort_keys=True).encode(),0o600)
    return {'status':'M73_WORKER_PATCH_INSTALLED',
            'receipt':str(folder/'receipt.json'),
            'klipper_restart_required':False,
            'postprint_motion_tested':False,
            'print_authorized':False}

def restore(receipt):
    root=BACKUP_ROOT
    path=Path(receipt)
    need(path.name=='receipt.json' and
         path.parent.parent==root and
         path.parent.name.startswith('m73-worker-') and
         not path.parent.is_symlink() and path.parent.is_dir(),
         'UNTRUSTED_RECEIPT_LOCATION')
    receipt_data,mode=read_file(path)
    record=json.loads(receipt_data)
    need(record.get('schema')=='rc16-m73-worker-hotfix-v1' and
         record.get('old_blob')==OLD_BLOB and
         record.get('new_blob')==NEW_BLOB and
         record.get('phase') in ('WORKER_PATCHED','BACKUP_COMPLETE'),
         'INCOMPATIBLE_PATCH_RECEIPT')
    old,_=read_file(path.parent/'original_worker.py')
    need(blob(old)==OLD_BLOB and sha(old)==record.get('old_sha256'),
         'PRIVATE_ORIGINAL_BACKUP_MISMATCH')
    current,mode=read_file(TARGET)
    need(blob(current)==NEW_BLOB and sha(current)==record.get('new_sha256'),
         'OWNER_EDIT_OR_UNKNOWN_WORKER_REFUSE_ROLLBACK')
    status()
    write_atomic(TARGET,old,record['source_mode'])
    need(blob(read_file(TARGET)[0])==OLD_BLOB,'SOURCE_RESTORE_HASH_MISMATCH')
    record['phase']='ORIGINAL_WORKER_RESTORED'
    write_atomic(path,json.dumps(record,sort_keys=True).encode(),0o600)
    return {'status':'ORIGINAL_WORKER_RESTORED',
            'klipper_restart_required':False,
            'print_authorized':False}

def main(argv=None):
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('action',choices=('check','install','rollback'))
    a.add_argument('--ack-idle-maintenance-window',action='store_true')
    a.add_argument('--receipt')
    args=a.parse_args(argv)
    try:
        if args.action!='check':
            need(args.ack_idle_maintenance_window,
                 'OWNER_NO_NEW_PRINTS_ACK_REQUIRED')
        if args.action=='check': result=check()
        elif args.action=='install': result=install()
        else:
            need(bool(args.receipt),'PRIVATE_RECEIPT_REQUIRED')
            result=restore(args.receipt)
        print(json.dumps(result,sort_keys=True,indent=2))
        return 0
    except Exception as err:
        print(json.dumps({
            'status':'REFUSED',
            'reason_code':str(err)[:110] if isinstance(err,Refused)
                else type(err).__name__,
            'print_authorized':False,'motion_authorized':False,
        },sort_keys=True,indent=2))
        return 2

if __name__=='__main__':
    raise SystemExit(main())
