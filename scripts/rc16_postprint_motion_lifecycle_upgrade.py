#!/usr/bin/env python3
"""RC16 inline PostPrint start boundary + exact event diagnostics.

Single exact-source transactional two-module upgrade. The genuine owner
printer gave postprint NOT_RUN due to motion event but old status had only
a boolean, incapable of distinguishing RatOS START_PRINT startup versus
later printing. A nonce-bound PRINTING_BEGAN command after protected
FINISH_GATE establishes the model-G-code boundary while retaining all real
post-calibration motor and homing invalidation. Print ends with unchanged
RatOS END_PRINT; no camera movement during install. Interactive sudo
and private exact source rollback; operator responsible for idle printer.
"""
import argparse
from datetime import datetime,timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import stat
import subprocess
import sys
import time
from urllib.request import urlopen
from urllib.parse import quote

REPO='peteoak/ratos-vaoc-auto-xy'
REV='2a2d0a44c02dd5f8b96dc91628207be42facd0d2'
BASE=Path('/home/pi/auto_xy')
BACKUPS=Path('/home/pi/AutoXY_Postprint_RC16_Backups')
MOONRAKER='http://127.0.0.1:7125'
MAX=512*1024
SIZE_STATUS=3*1024*1024
SERVICE_TIMEOUT=120
STARTUP_TIMEOUT=85
SUDO_TIMEOUT=120
_LAST_RECEIPT=None

# Source path, installed path, exact frozen v2.3 blob, exact new blob.
# source path, source destination relative to /home/pi/auto_xy,
# exact old v2.3 + confirmed PR57 worker blobs, reviewed inline candidate.
# source candidate, exact installed module path relative to BASE,
# old inline addon and upgraded signed-terminal-anchor addon Git blobs.
SOURCES=(
 ('src/auto_xy_postprint_inline_motion_rc16.py',
  'klipper/auto_xy_postprint_rc16.py',
  '5d64b029070991c48eb1d789253366129cb029c6',
  '07f1a4e7ce3b410f91cfbee54fac1f77bd1ddc12'),
 ('src/tools/rc16_postprint_inline_lifecycle_rc16.py',
  'workers/rc16_postprint_terminal_lab.py',
  'b24ff8ffe6331eb31cb8c8779c895991efd9c6e6',
  '93929e2db9a7974612db673ac65fbfad27f8390b'),
)
HANDOFF_BLOBS=('d073b459a14388629894437516516c408052b640',
               '71cc8cea1655fa0c76c3a32f929519067352f914')
def approved_original_blobs(dest,old):
    return (old,)

class Refuse(ValueError):
    pass

def need(ok,code):
    if not ok:raise Refuse(code)

def git_blob(data):
    return hashlib.sha1(b'blob '+str(len(data)).encode('ascii')+
                        b'\0'+data).hexdigest()

def sha(data):
    return hashlib.sha256(data).hexdigest()

def _check_dir(path):
    need(path.is_dir() and not path.is_symlink(),'UNTRUSTED_SOURCE_DIRECTORY')

def read(path):
    need(path.parent.is_dir() and not path.parent.is_symlink()
         and not path.is_symlink(),'UNTRUSTED_SOURCE_PATH')
    st=path.lstat()
    need(stat.S_ISREG(st.st_mode) and st.st_nlink==1 and
         0<st.st_size<=MAX and st.st_uid==os.getuid(),
         'UNTRUSTED_SOURCE_OWNER_SIZE_OR_TYPE')
    fd=os.open(str(path),os.O_RDONLY|getattr(os,'O_NOFOLLOW',0))
    with os.fdopen(fd,'rb') as handle:
        before=os.fstat(handle.fileno())
        data=handle.read(MAX+1)
        after=os.fstat(handle.fileno())
    need(len(data)<=MAX and len(data)>0 and
         (before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns)==
         (after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns) and
         before.st_ino==st.st_ino,'SOURCE_CHANGED_DURING_READ')
    return data,stat.S_IMODE(st.st_mode)

def fsync_parent(path):
    fd=os.open(str(path.parent),os.O_RDONLY|getattr(os,'O_DIRECTORY',0))
    try:os.fsync(fd)
    finally:os.close(fd)

def atomic(path,data,mode):
    need(path.parent.is_dir() and not path.parent.is_symlink() and
         not path.is_symlink() and 0<len(data)<=MAX,
         'INVALID_ATOMIC_WRITE')
    tmp=path.with_name('.'+path.name+'.sdreset-'+secrets.token_hex(8))
    fd=os.open(str(tmp),os.O_WRONLY|os.O_CREAT|os.O_EXCL|
               getattr(os,'O_NOFOLLOW',0),mode)
    try:
        with os.fdopen(fd,'wb') as f:
            os.fchmod(f.fileno(),mode)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(str(tmp),str(path))
        fsync_parent(path)
    finally:
        if tmp.exists():tmp.unlink()

def _http(path):
    with urlopen(MOONRAKER+path,timeout=10) as response:
        data=response.read(SIZE_STATUS+1)
    need(len(data)<=SIZE_STATUS,'MONITOR_RESPONSE_TOO_LARGE')
    return json.loads(data.decode())['result']

def runtime(expect_inline=True,expect_footer_fix=True,expect_start_lifecycle=False):
    info=_http('/printer/info')
    need(info.get('state')=='ready','KLIPPER_NOT_READY')
    names=('configfile','print_stats','virtual_sdcard','gcode_macro _VAOC',
           'auto_xy_ratos_handoff_rc16','save_variables')
    qs='&'.join(quote(name,safe='') for name in names)
    status=_http('/printer/objects/query?'+qs)['status']
    cfg=status.get('configfile',{}).get('config',{})
    need(isinstance(cfg,dict) and
         all(x in cfg for x in (
            'auto_xy_gate','auto_xy_ratos_handoff_rc16',
            'auto_xy_postprint_rc16','gcode_macro END_PRINT',
            'gcode_macro AUTO_XY_POSTPRINT_NEXT_ON',
            'gcode_macro AUTO_XY_POSTPRINT_NEXT_OFF',
            'gcode_macro AUTO_XY_POSTPRINT_STATUS')),
         'REQUIRED_RC16_POSTPRINT_CONFIG_NOT_LOADED')
    need('control' in cfg.get('heater_bed',{}),
         'HEATER_BED_SAVED_PID_CONTROL_NOT_LOADED')
    post=_http('/printer/objects/query?auto_xy_postprint_rc16'
               )['status'].get('auto_xy_postprint_rc16',{})
    handoff=status.get('auto_xy_ratos_handoff_rc16',{})
    need(handoff.get('enabled') is True and
         handoff.get('armed') is True and
         handoff.get('busy') is False and
         handoff.get('sd_api_guarded') is True and
         handoff.get('resume_api_guarded') is True,
         'PROTECTED_HANDOFF_NOT_IDLE_GUARDED')
    need(post.get('enabled') is True and
         post.get('hook_installed') is True and
         post.get('ready_phase')==('INLINE_COMMAND_ARMED' if expect_inline
                                   else 'HANDLERS_ARMED') and
         post.get('cancel_entry_guard_healthy') is True and
         post.get('next_print_armed') is False and
         post.get('active_postprint_session') is False and
         post.get('owner_mechanical_clearance_ack') is False,
         'POSTPRINT_NOT_DISARMED_OR_GUARDED')
    if expect_inline:
        need(post.get('inline_command_registered') is True and
             post.get('replaces_end_print') is False and
             post.get('replaces_finish_gate') is False,
             'INLINE_NATIVE_END_PRINT_OWNERSHIP_NOT_VERIFIED')
    if expect_footer_fix:
        need(post.get('terminal_position_proof')=='SIGNED_INLINE_ANCHOR_V2',
             'NEW_SIGNED_TERMINAL_GUARD_NOT_LOADED')
    if expect_start_lifecycle:
        need(post.get('printing_start_marker')=='AUTHENTICATED_PRINTING_BEGAN_V1'
             and post.get('printing_began') is False,
             'NEW_AUTHENTICATED_PRINT_START_LIFECYCLE_NOT_LOADED')
    print_state=status.get('print_stats',{}).get('state')
    need(print_state in ('standby','complete','cancelled'),
         'ACTIVE_OR_UNKNOWN_PRINT_STATS')
    sd=status.get('virtual_sdcard',{})
    # Klipper may retain the finished filename after a job is complete.
    # The existing protected handoff, print_stats, and virtual-SD active
    # status must all prove idle. Never issue a RESET_FILE or M24 merely
    # to make a preflight pass, and never permit an error/paused job.
    need(sd.get('is_active') is False,
         'ACTIVE_VIRTUAL_SD_FILE')
    need(status.get('gcode_macro _VAOC',{}).get('is_started') is False,
         'NATIVE_VAOC_ACTIVE')
    flags=status.get('save_variables',{}).get('variables',{})
    need(isinstance(flags,dict) and
         all(flags.get(k) in (None,False,0,'0') for k in
             ('auto_xy_v2_fault','auto_xy_v2_in_progress')),
         'SAVED_AUTOXY_FAULT_OR_PROGRESS')
    return {'status':('POST_START_LIFECYCLE_IDLE_PROTECTED' if expect_start_lifecycle
                       else 'SIGNED_TERMINAL_RUNTIME_IDLE_PROTECTED'),
            'print_authorized':False,'postprint_motion_authorized':False}

def _systemd_props():
    ctl=shutil.which('systemctl')
    need(bool(ctl),'SYSTEMCTL_UNAVAILABLE')
    try:
        p=subprocess.run(
            [ctl,'show','klipper.service','--no-pager',
             '--property=MainPID,InvocationID,ActiveState,SubState'],
            stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,timeout=8,check=False)
    except (OSError,subprocess.TimeoutExpired):
        raise Refuse('SYSTEMD_STATUS_UNKNOWN')
    need(p.returncode==0 and len(p.stdout)<=4096,
         'SYSTEMD_STATUS_UNAVAILABLE')
    props={}
    for raw in p.stdout.decode('ascii','replace').splitlines():
        key,sep,value=raw.partition('=')
        if sep and key in ('MainPID','InvocationID','ActiveState','SubState'):
            need(len(value)<90 and key not in props,
                 'UNTRUSTED_SYSTEMD_STATUS')
            props[key]=value
    need(props.get('ActiveState')=='active' and
         props.get('SubState')=='running' and
         props.get('MainPID','').isdigit() and
         int(props['MainPID'])>0,'KLIPPER_SERVICE_NOT_RUNNING')
    return props

def _different_generation(old,new):
    if (old.get('InvocationID') and new.get('InvocationID') and
            len(old['InvocationID'])==32 and len(new['InvocationID'])==32):
        return old['InvocationID']!=new['InvocationID']
    return old['MainPID']!=new['MainPID']

def _tty_sudo():
    need(os.isatty(0) and (os.isatty(1) or os.isatty(2)),
         'INTERACTIVE_SUDO_TTY_REQUIRED')
    sudo=shutil.which('sudo')
    need(bool(sudo),'SUDO_NOT_FOUND')
    try:
        p=subprocess.run([sudo,'-v'],stdin=None,stdout=None,stderr=None,
                         check=False,timeout=SUDO_TIMEOUT)
    except (OSError,subprocess.TimeoutExpired):
        raise Refuse('INTERACTIVE_SUDO_FAILED')
    need(p.returncode==0,'INTERACTIVE_SUDO_REFUSED')

def _restart(old,expect_inline=True,expect_footer_fix=True,
             expect_start_lifecycle=False):
    sudo=shutil.which('sudo')
    ctl=shutil.which('systemctl')
    need(sudo and ctl,'RESTART_COMMAND_UNAVAILABLE')
    try:
        p=subprocess.run([sudo,ctl,'restart','klipper'],
             stdin=None,stdout=None,stderr=None,
             check=False,timeout=SERVICE_TIMEOUT)
    except (OSError,subprocess.TimeoutExpired):
        raise Refuse('SERVICE_RESTART_COMMAND_FAILED')
    need(p.returncode==0,'SERVICE_RESTART_EXIT_NONZERO')
    deadline=time.monotonic()+STARTUP_TIMEOUT
    prev=None
    while time.monotonic()<deadline:
        try:
            current=_systemd_props()
            if _different_generation(old,current):
                if (prev is not None and
                    prev.get('MainPID')==current.get('MainPID') and
                    prev.get('InvocationID')==current.get('InvocationID')):
                    break
                prev=current
            else:
                prev=None
        except (OSError,Refuse):prev=None
        time.sleep(1)
    else:
        raise Refuse('NEW_KLIPPER_SERVICE_GENERATION_NOT_VERIFIED')
    while time.monotonic()<deadline:
        try:
            return runtime(expect_inline=expect_inline,
                           expect_footer_fix=expect_footer_fix,
                           expect_start_lifecycle=expect_start_lifecycle)
        except Exception:
            time.sleep(1)
    raise Refuse('LOADED_POSTPRINT_RUNTIME_NOT_VERIFIED_AFTER_RESTART')

def _old():
    _check_dir(BASE)
    # The native six-gate protected print coordinator must remain exactly
    # the reviewed v2.3 source; never install against an unknown PR58 handoff.
    need(git_blob(read(BASE/'klipper/auto_xy_ratos_handoff_rc16.py')[0])
         in HANDOFF_BLOBS,'PROTECTED_HANDOFF_SOURCE_NOT_REVIEWED')
    _check_dir(BASE/'workers')
    _check_dir(BASE/'klipper')
    found={}
    for source,dest,old,new in SOURCES:
        data,mode=read(BASE/dest)
        current=git_blob(data)
        need(current in approved_original_blobs(dest,old)+(new,),
             'UNKNOWN_OWNER_EDITED_INSTALLED_SOURCE')
        found[dest]={'source':source,'old':old,'new':new,
                     'approved_originals':approved_original_blobs(dest,old),
                     'blob':current,'bytes':data,'mode':mode}
    return found

def _new_candidates():
    payload={}
    for source,dest,old,new in SOURCES:
        url=('https://raw.githubusercontent.com/'+REPO+'/'+REV+'/'+source)
        with urlopen(url,timeout=20) as r:
            buf=r.read(MAX+1)
        need(0<len(buf)<=MAX and git_blob(buf)==new,
             'DOWNLOADED_SOURCE_NOT_REVIEWED')
        payload[dest]=buf
    return payload

def _backup_dir():
    _check_dir(BACKUPS)
    box=BACKUPS/('inline-motion-two-files-'+datetime.now(timezone.utc).strftime(
        '%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(6))
    box.mkdir(mode=0o700)
    os.chmod(box,0o700)
    fsync_parent(box)
    return box

def _receipt(box,state):
    atomic(box/'receipt.json',json.dumps(
        state,sort_keys=True,indent=2).encode('ascii'),0o600)

def _snapshot_receipt(box):
    _check_dir(BACKUPS)
    need(box.parent==BACKUPS and box.name.startswith('inline-motion-two-files-')
         and not box.is_symlink() and box.is_dir(),
         'UNREVIEWED_BACKUP_DIRECTORY')
    raw,_=read(box/'receipt.json')
    doc=json.loads(raw)
    need(doc.get('schema')=='rc16-postprint-inline-motion-v1'
         and doc.get('candidate_revision')==REV,
         'UNREVIEWED_RECEIPT_CONTENT')
    return doc

def _restore(box,doc):
    # Validate every restore target and private backup before the first
    # write; never overwrite owner-edited source, including mode changes.
    originals={}
    for idx,(source,dest,old,new) in enumerate(SOURCES):
        entry=doc['files'][dest]
        data,_=read(box/('original_%d.py'%idx))
        need(git_blob(data)==entry['original_blob'] and
             git_blob(data) in approved_original_blobs(dest,old) and
             sha(data)==entry['original_sha256'],
             'PRIVATE_BACKUP_CORRUPTED')
        current,mode=read(BASE/dest)
        need(git_blob(current) in (entry['original_blob'],new) and
             mode==entry['mode'],'OWNER_EDIT_OR_MODE_REFUSE_RESTORE')
        originals[dest]=(data,mode)
    for source,dest,old,new in SOURCES:
        data,mode=originals[dest]
        if git_blob(read(BASE/dest)[0])!=doc['files'][dest]['original_blob']:
            atomic(BASE/dest,data,mode)
        need(git_blob(read(BASE/dest)[0])==doc['files'][dest]['original_blob'],
             'SOURCE_RESTORE_HASH_MISMATCH')
    doc['phase']='ORIGINAL_SOURCES_RESTORED'
    _receipt(box,doc)

def check():
    current=_old()
    need(all(x['blob'] in x['approved_originals']+(x['new'],)
             for x in current.values()),'UNEXPECTED_INSTALLED_SOURCE')
    state='ORIGINAL_INLINE_SOURCE' if all(
        x['blob'] in x['approved_originals'] for x in current.values()) else (
        'MOTION_LIFECYCLE_ALREADY_PRESENT' if all(
            x['blob']==x['new'] for x in current.values())
        else 'PARTIAL_OR_MIXED_SOURCE')
    need(state!='PARTIAL_OR_MIXED_SOURCE',
         'PARTIAL_OR_MIXED_SOURCE_MANUAL_REVIEW')
    live=runtime(expect_inline=True,expect_footer_fix=True,
                 expect_start_lifecycle=state!='ORIGINAL_INLINE_SOURCE')
    old=_systemd_props()
    return {'status':'READY_FOR_SUPERVISED_MOTION_LIFECYCLE_FIX' if
            state=='ORIGINAL_INLINE_SOURCE' else
            'MOTION_LIFECYCLE_ALREADY_PRESENT',
            'files':2,'changes_made':False,
            'requires_interactive_sudo_for_install':True,
            'klipper_service_running':bool(old),
            'runtime':live['status'],
            'print_authorized':False}

def install():
    global _LAST_RECEIPT
    verified=check()
    need(verified['status']=='READY_FOR_SUPERVISED_MOTION_LIFECYCLE_FIX',
         'MOTION_LIFECYCLE_ALREADY_PRESENT')
    # Authenticate before creating private backups or changing originals.
    _tty_sudo()
    payload=_new_candidates()
    originals=_old()
    need(all(x['blob'] in x['approved_originals']
             for x in originals.values()),
         'SOURCES_CHANGED_SINCE_PREFLIGHT')
    live=runtime(expect_inline=True,expect_footer_fix=True,
                 expect_start_lifecycle=False)
    service_before=_systemd_props()
    box=_backup_dir()
    _LAST_RECEIPT=str(box/'receipt.json')
    doc={'schema':'rc16-postprint-inline-motion-v1',
         'candidate_revision':REV,
         'phase':'BACKUP_IN_PROGRESS',
         'files':{}}
    for idx,(source,dest,old,new) in enumerate(SOURCES):
        data=originals[dest]['bytes']
        doc['files'][dest]={
            'old_blob':old,'new_blob':new,
            'original_blob':originals[dest]['blob'],
            'original_sha256':sha(data),
            'candidate_sha256':sha(payload[dest]),
            'mode':originals[dest]['mode']}
        atomic(box/('original_%d.py'%idx),data,0o600)
        need(sha(read(box/('original_%d.py'%idx))[0])==sha(data),
             'PRIVATE_BACKUP_READBACK_MISMATCH')
    doc['phase']='BACKUP_COMPLETE'
    _receipt(box,doc)
    try:
        need(runtime(expect_inline=True,expect_footer_fix=True,
                     expect_start_lifecycle=False)['status']==live['status'],
             'RUNTIME_CHANGED_DURING_PRIVATE_BACKUP')
        need(all(git_blob(read(BASE/dest)[0])==
                 originals[dest]['blob']
                 for _,dest,old,_ in SOURCES),
             'SOURCE_CHANGED_AFTER_BACKUP')
        for _,dest,old,new in SOURCES:
            atomic(BASE/dest,payload[dest],originals[dest]['mode'])
            need(git_blob(read(BASE/dest)[0])==new,
                 'NEW_SOURCE_HASH_NOT_MATCHED')
        doc['phase']='SOURCES_INSTALLED'
        _receipt(box,doc)
        _restart(service_before,expect_inline=True,expect_footer_fix=True,
                 expect_start_lifecycle=True)
        doc['phase']='NEW_RUNTIME_VERIFIED'
        _receipt(box,doc)
        return {'status':'NEW_RUNTIME_VERIFIED',
                'source_state':'POST_START_LIFECYCLE_SOURCES_VERIFIED',
                'postprint_motion_authorized':False,
                'physical_printer_tested':False,
                'receipt':str(box/'receipt.json')}
    except Exception as err:
        doc['phase']='INSTALL_FAILED'
        doc['failure_type']=type(err).__name__
        _receipt(box,doc)
        try:
            _restore(box,doc)
            try:
                recovery_baseline=_systemd_props()
            except Refuse:
                # First failed restart may have left Klipper stopped.
                # Another supervised sudo restart still must produce an
                # independently different, stable running generation.
                recovery_baseline=service_before
            _restart(recovery_baseline,expect_inline=True,
                     expect_footer_fix=True,expect_start_lifecycle=False)
            doc['phase']='ORIGINAL_RUNTIME_VERIFIED'
            _receipt(box,doc)
        except Exception:
            # File/hash state is preserved in the private receipt, never
            # claim runtime or restored source success by inference.
            raise Refuse('INSTALL_FAILED_RECOVERY_REQUIRES_RECEIPT_REVIEW')
        raise Refuse('INSTALL_FAILED_ORIGINAL_RUNTIME_VERIFIED')

def rollback(receipt,ack_offline_recovery=False):
    path=Path(receipt)
    need(path.name=='receipt.json' and path.parent.parent==BACKUPS,
         'UNREVIEWED_RECEIPT_PATH')
    box=path.parent
    doc=_snapshot_receipt(box)
    need(doc.get('phase') in (
        'BACKUP_COMPLETE','SOURCES_INSTALLED','INSTALL_FAILED',
        'NEW_RUNTIME_VERIFIED','ORIGINAL_SOURCES_RESTORED'),
        'RECEIPT_NOT_A_VALID_ACTIVE_PATCH')
    try:
        runtime(expect_inline=True,expect_footer_fix=True,
                expect_start_lifecycle=True)  # refuse known active print
    except Refuse as err:
        # Never bypass a KNOWN active job or a failed guard; only permit
        # explicitly owner-confirmed physical idle when Klipper is down.
        if str(err) not in ('KLIPPER_NOT_READY',) or not ack_offline_recovery:
            raise
    _tty_sudo()
    try:
        old=_systemd_props()
    except Refuse:
        need(ack_offline_recovery,'LIVE_SERVICE_STATUS_REQUIRED_FOR_RECOVERY')
        old={'MainPID':'0','InvocationID':'0'*32}
    _restore(box,doc)
    _restart(old,expect_inline=True,expect_footer_fix=True,
             expect_start_lifecycle=False)
    doc['phase']='ORIGINAL_RUNTIME_VERIFIED'
    _receipt(box,doc)
    return {'status':'ORIGINAL_RUNTIME_VERIFIED',
            'print_authorized':False}

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('check','status','install','rollback'))
    parser.add_argument('--ack-idle-maintenance-window',action='store_true')
    parser.add_argument('--receipt')
    parser.add_argument('--ack-offline-recovery',action='store_true')
    args=parser.parse_args(argv)
    try:
        if args.action in ('check','status'):
            result=check()
        else:
            need(args.ack_idle_maintenance_window,
                 'OWNER_NO_NEW_PRINTS_ACK_REQUIRED')
            if args.action=='install':
                result=install()
            else:
                need(bool(args.receipt),'PRIVATE_RECEIPT_REQUIRED')
                result=rollback(args.receipt,
                                ack_offline_recovery=args.ack_offline_recovery)
        print(json.dumps(result,sort_keys=True,indent=2))
        return 0
    except Exception as e:
        print(json.dumps({'status':'REFUSED',
             'reason_code':str(e)[:100] if isinstance(e,Refuse)
                           else type(e).__name__,
             'print_authorized':False,
             'postprint_motion_authorized':False,
             'private_receipt':_LAST_RECEIPT},indent=2))
        return 2

if __name__=='__main__':
    raise SystemExit(main())
