#!/usr/bin/env python3
"""RC16 OPTIONAL final-only END_PRINT hook: private transactional source upgrade.

Source only: original protected AutoXY six gates, PR62 G-code worker, RatOS
END_PRINT, user macros, printer.cfg, SAVE_CONFIG, and offsets are unchanged.
Postprint camera movement remains DEFAULT OFF until the actual native RatOS
macro and finished-part clearance have been owner-qualified separately.

Interactive owner SSH installation; owner prevents new print starts.
"""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path
import secrets
import shutil
import stat
import subprocess
import sys
import time
from datetime import datetime,timezone
from urllib.request import urlopen
from urllib.parse import quote

REPO='peteoak/ratos-vaoc-auto-xy'
REV='d031e4a54289d2c06752891143866a26b371b3af'
BASE=Path('/home/pi/auto_xy')
BACKUPS=Path('/home/pi/AutoXY_Postprint_RC16_Backups')
MOONRAKER='http://127.0.0.1:7125'
MAX=512*1024
MAX_REPLY=3*1024*1024
LAST_RECEIPT=None
# Source, installed relative to BASE/klipper, reviewed original Git blob or
# None (must be absent), reviewed new Git blob.
SOURCES=(
 ('src/auto_xy_postprint_final_only_end_hook_rc16.py',
  'auto_xy_postprint_rc16.py',
  '07f1a4e7ce3b410f91cfbee54fac1f77bd1ddc12',
  '7cfcef7f9f732cc59eca7e67c725845dd5fa9e8b'),
 ('src/auto_xy_postprint_user_end_hook_rc16.py',
  'auto_xy_postprint_user_end_hook_rc16.py',None,
  'e752378fb7712c05398cb7413618355e03e894eb'),
 ('src/auto_xy_postprint_final_only_camera_rc16.py',
  'auto_xy_postprint_final_only_camera_rc16.py',None,
  '30c14b7936d11075dc29ac81213e928c0b45b8bb'),
 ('src/auto_xy_postprint_final_only_report_rc16.py',
  'auto_xy_postprint_final_only_report_rc16.py',None,
  '28eb31a987d0a725715d0fb8d08949a565977707'),
 ('src/auto_xy_postprint_final_only_policy_rc16.py',
  'auto_xy_postprint_final_only_policy_rc16.py',None,
  '448fd9e7e461cb51d28bcef4c63aa78fd24ee899'),
 ('src/auto_xy_postprint_final_only_coordinator_rc16.py',
  'auto_xy_postprint_final_only_coordinator_rc16.py',None,
  '8ca77fac191ab3733110aa45c09c427242664f3d'),
)
HANDOFF_BLOBS=(
 'd073b459a14388629894437516516c408052b640',
 '71cc8cea1655fa0c76c3a32f929519067352f914')
WORKER_BLOB='93929e2db9a7974612db673ac65fbfad27f8390b'
SCHEMA='rc16-postprint-final-only-native-hook-v1'
PREFIX='final-only-end-hook-'
class Refuse(RuntimeError):pass
def need(v,why):
    if not v:raise Refuse(why)
def sha(x):return hashlib.sha256(x).hexdigest()
def blob(x):
    return hashlib.sha1(b'blob '+str(len(x)).encode()+b'\0'+x).hexdigest()
def safedir(d):
    need(d.is_dir() and not d.is_symlink() and
         d.stat().st_uid==os.getuid(),'UNTRUSTED_SOURCE_DIRECTORY')
def read(path):
    safedir(path.parent)
    need(path.exists() and not path.is_symlink(),
         'SOURCE_MISSING_OR_SYMLINK')
    st=path.lstat()
    need(stat.S_ISREG(st.st_mode) and st.st_nlink==1 and
         st.st_uid==os.getuid() and 0<st.st_size<=MAX,
         'SOURCE_OWNER_OR_SIZE_UNTRUSTED')
    fd=os.open(str(path),os.O_RDONLY|getattr(os,'O_NOFOLLOW',0))
    with os.fdopen(fd,'rb') as f:
        before=os.fstat(f.fileno()); data=f.read(MAX+1); after=os.fstat(f.fileno())
    need(0<len(data)<=MAX and
         (before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns)==
         (after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns),
         'SOURCE_CHANGED_WHILE_READING')
    return data,stat.S_IMODE(st.st_mode)
def parent_sync(path):
    fd=os.open(str(path.parent),os.O_RDONLY|getattr(os,'O_DIRECTORY',0))
    try:os.fsync(fd)
    finally:os.close(fd)
def atomic(path,data,mode):
    safedir(path.parent)
    need(not path.is_symlink() and 0<len(data)<=MAX,
         'INVALID_ATOMIC_DESTINATION')
    tmp=path.with_name('.'+path.name+'.autoxy-'+secrets.token_hex(8))
    fd=os.open(str(tmp),os.O_WRONLY|os.O_CREAT|os.O_EXCL|
               getattr(os,'O_NOFOLLOW',0),mode)
    try:
        with os.fdopen(fd,'wb') as f:
            os.fchmod(f.fileno(),mode)
            f.write(data);f.flush();os.fsync(f.fileno())
        os.replace(str(tmp),str(path));parent_sync(path)
    finally:
        if tmp.exists():tmp.unlink()
def moon(path):
    with urlopen(MOONRAKER+path,timeout=10) as r:
        data=r.read(MAX_REPLY+1)
    need(0<len(data)<=MAX_REPLY,'MOONRAKER_RESPONSE_UNTRUSTED')
    return json.loads(data.decode())['result']
def running():
    ctl=shutil.which('systemctl')
    need(bool(ctl),'SYSTEMCTL_NOT_FOUND')
    out=subprocess.run([ctl,'show','klipper.service','--no-pager',
            '--property=MainPID,InvocationID,ActiveState,SubState'],
            stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,timeout=10,check=False)
    need(out.returncode==0,'SERVICE_QUERY_FAILED')
    data=dict(x.split('=',1) for x in out.stdout.decode('ascii','replace').splitlines()
              if '=' in x)
    need(data.get('ActiveState')=='active' and
         data.get('SubState')=='running' and
         data.get('MainPID','').isdigit() and
         int(data['MainPID'])>0,'KLIPPER_SERVICE_NOT_RUNNING')
    return data
def sudo_auth():
    need(os.isatty(0),'INTERACTIVE_SSH_TTY_REQUIRED')
    sudo=shutil.which('sudo')
    need(bool(sudo),'SUDO_NOT_FOUND')
    p=subprocess.run([sudo,'-v'],stdin=None,stdout=None,stderr=None,
                     timeout=120,check=False)
    need(p.returncode==0,'SUDO_AUTHENTICATION_REFUSED')
def generation_changed(before,after):
    a=before.get('InvocationID');b=after.get('InvocationID')
    if a and b and len(a)==len(b)==32:
        return a!=b
    return before['MainPID']!=after['MainPID']
def live(expect_new=False):
    need(moon('/printer/info').get('state')=='ready','KLIPPER_NOT_READY')
    names=('configfile','print_stats','virtual_sdcard','gcode_macro _VAOC',
           'auto_xy_ratos_handoff_rc16','save_variables')
    status=moon('/printer/objects/query?'+
        '&'.join(quote(n,safe='') for n in names))['status']
    cfg=status.get('configfile',{}).get('config',{})
    required=('auto_xy_gate','auto_xy_ratos_handoff_rc16',
              'auto_xy_postprint_rc16','gcode_macro END_PRINT',
              'gcode_macro START_PRINT',
              'gcode_macro _USER_END_PRINT_PARK',
              'gcode_macro _VAOC_START','gcode_macro _START_VAOC',
              'gcode_macro _VAOC_END','gcode_macro _VAOC_LOAD_TOOL',
              'gcode_macro _VAOC_MOVE')
    need(all(n in cfg for n in required),
         'REQUIRED_RATOS_VAOC_OR_END_HOOK_NOT_LOADED')
    need('control' in cfg.get('heater_bed',{}),
         'HEATER_BED_PID_NOT_LOADED')
    hook=cfg['gcode_macro _USER_END_PRINT_PARK'].get('gcode','')
    need(isinstance(hook,str) and not hook.strip(),
         'NONEMPTY_OWNER_END_PRINT_HOOK_REFUSED')
    end=cfg['gcode_macro END_PRINT'].get('gcode','')
    need(isinstance(end,str) and
         'SET_GCODE_VARIABLE MACRO=START_PRINT VARIABLE=is_printing_gcode VALUE=False' in end and
         re.search(r'(?m)^[ \t]*_USER_END_PRINT_PARK(?:[ \t]|$)',end)
         and re.search(r'(?m)^[ \t]*_END_PRINT_PARK[ \t]*$',end)
         and re.search(r'(?m)^[ \t]*M84[ \t]*$',end)
         and end.index('_USER_END_PRINT_PARK') <
             re.search(r'(?m)^[ \t]*_END_PRINT_PARK[ \t]*$',end).start()
         and re.search(r'(?m)^[ \t]*_END_PRINT_PARK[ \t]*$',end).start() <
             re.search(r'(?m)^[ \t]*M84[ \t]*$',end).start(),
         'NATIVE_END_PRINT_PHASE_ORDER_NOT_REVIEWED')
    hand=status['auto_xy_ratos_handoff_rc16']
    need(all(hand.get(k) is True for k in (
           'enabled','armed','sd_api_guarded','resume_api_guarded'))
         and hand.get('busy') is False,
         'ORIGINAL_PROTECTED_HANDOFF_NOT_IDLE')
    pp=moon('/printer/objects/query?auto_xy_postprint_rc16'
            )['status']['auto_xy_postprint_rc16']
    need(pp.get('enabled') is True and
         pp.get('hook_installed') is True and
         pp.get('cancel_entry_guard_healthy') is True and
         pp.get('next_print_armed') is False and
         pp.get('active_postprint_session') is False and
         pp.get('owner_mechanical_clearance_ack') is False and
         pp.get('replaces_end_print') is False and
         pp.get('replaces_finish_gate') is False,
         'ORIGINAL_POSTPRINT_RUNTIME_NOT_IDLE_GUARDED')
    need(pp.get('terminal_position_proof')=='SIGNED_INLINE_ANCHOR_V2' and
         pp.get('printing_start_marker')=='AUTHENTICATED_PRINTING_BEGAN_V1',
         'EXACT_PR62_RUNTIME_NOT_ESTABLISHED')
    if expect_new:
        need(pp.get('postprint_measurement_type')=='ABSOLUTE_FINAL_XY_V1'
             and pp.get('original_end_hook_registered') is True
             and pp.get('native_vaoc_active_print_qualified') is False,
             'NEW_HOOK_RUNTIME_OR_DEFAULT_OFF_NOT_VERIFIED')
    need(status.get('print_stats',{}).get('state') in (
         'standby','complete','cancelled'),'PRINT_NOT_SAFELY_IDLE')
    need(status.get('virtual_sdcard',{}).get('is_active') is False,
         'ACTIVE_SD_FILE')
    need(status.get('gcode_macro _VAOC',{}).get('is_started') is False,
         'NATIVE_VAOC_ACTIVE')
    flags=status.get('save_variables',{}).get('variables',{})
    need(all(flags.get(k) in (None,False,0,'0') for k in (
         'auto_xy_v2_fault','auto_xy_v2_in_progress')),
         'AUTOXY_SAVED_FAULT_OR_PROGRESS')
    return {'status':'FINAL_ONLY_NATIVE_HOOK_IDLE_GUARDED'
                     if expect_new else 'ORIGINAL_PR62_IDLE_GUARDED'}
def files():
    safedir(BASE);safedir(BASE/'klipper');safedir(BASE/'workers')
    need(blob(read(BASE/'klipper/auto_xy_ratos_handoff_rc16.py')[0])
         in HANDOFF_BLOBS,'ORIGINAL_PROTECTED_HANDOFF_SOURCE_UNKNOWN')
    need(blob(read(BASE/'workers/rc16_postprint_terminal_lab.py')[0])
         ==WORKER_BLOB,'ORIGINAL_SIGNED_FILE_WORKER_CHANGED')
    out={}
    for source,dest,old,new in SOURCES:
        path=BASE/'klipper'/dest
        exists=path.exists() or path.is_symlink()
        if exists:
            data,mode=read(path)
            present=blob(data)
        else:
            data=None;mode=0o644;present=None
        need(present in (old,new),'UNKNOWN_OWNER_MODIFIED_POSTPRINT_SOURCE')
        out[dest]={'path':path,'source':source,'old':old,'new':new,
                   'data':data,'mode':mode,'blob':present}
    return out
def inspect():
    old=files()
    need(all(x['blob']==x['old'] for x in old.values()) or
         all(x['blob']==x['new'] for x in old.values()),
         'PARTIAL_SOURCE_STATE_REFUSED')
    new=all(x['blob']==x['new'] for x in old.values())
    state=live(expect_new=new)
    service=running()
    return {'status':'FINAL_ONLY_CODE_INSTALLED_DEFAULT_OFF' if new
            else 'READY_FOR_SUPERVISED_FINAL_ONLY_SOURCE_INSTALL',
            'files':len(SOURCES),'changes_made':False,
            'runtime':state['status'],'service_active':bool(service),
            'camera_motion_qualified':False,
            'print_authorized':False}
def downloads():
    payload={}
    for source,dest,old,new in SOURCES:
        with urlopen('https://raw.githubusercontent.com/'+REPO+'/'+REV+
                     '/'+source,timeout=20) as r:
            buf=r.read(MAX+1)
        need(0<len(buf)<=MAX and blob(buf)==new,
             'CANDIDATE_SOURCE_HASH_REFUSED')
        payload[dest]=buf
    return payload
def receipt(box,doc):
    atomic(box/'receipt.json',
           json.dumps(doc,sort_keys=True,indent=2).encode('ascii'),0o600)
def make_box():
    safedir(BACKUPS)
    path=BACKUPS/(PREFIX+datetime.now(timezone.utc).strftime(
        '%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(6))
    path.mkdir(mode=0o700)
    os.chmod(path,0o700)
    parent_sync(path)
    return path
def restore(box,doc):
    originals={}
    for i,(source,dest,old,new) in enumerate(SOURCES):
        entry=doc['files'][dest]
        original_blob=entry['old_blob']
        if old is None:
            need(original_blob is None,'CORRUPT_MISSING_SOURCE_RECORD')
            original=None
        else:
            original,_=read(box/('original_%d.py'%i))
            need(blob(original)==original_blob==old and
                 sha(original)==entry['sha256'],
                 'PRIVATE_BACKUP_CORRUPTED')
        path=BASE/'klipper'/dest
        if path.exists() or path.is_symlink():
            current,mode=read(path)
            need(blob(current) in (original_blob,new) and
                 mode==entry['mode'],
                 'OWNER_EDIT_OR_SOURCE_MODE_REFUSED')
        else:
            need(original_blob is None,'ORIGINAL_SOURCE_DISAPPEARED')
        originals[dest]=original
    for source,dest,old,new in SOURCES:
        path=BASE/'klipper'/dest
        data=originals[dest]
        if data is None:
            if path.exists():
                path.unlink()
                parent_sync(path)
        elif not path.exists() or blob(read(path)[0])!=old:
            atomic(path,data,doc['files'][dest]['mode'])
        need((not path.exists()) if old is None else
             blob(read(path)[0])==old,'ORIGINAL_RESTORE_FAILED')
    doc['phase']='ORIGINAL_SOURCES_RESTORED'
    receipt(box,doc)
def restart(before,expect_new):
    sudo=shutil.which('sudo');ctl=shutil.which('systemctl')
    need(bool(sudo and ctl),'SYSTEMD_OR_SUDO_UNAVAILABLE')
    p=subprocess.run([sudo,ctl,'restart','klipper'],
           stdin=None,stdout=None,stderr=None,check=False,timeout=120)
    need(p.returncode==0,'KLIPPER_RESTART_NONZERO')
    deadline=time.monotonic()+95
    previous=None
    while time.monotonic()<deadline:
        try:
            now=running()
            if generation_changed(before,now):
                if (previous is not None and
                    previous.get('InvocationID')==now.get('InvocationID') and
                    previous.get('MainPID')==now.get('MainPID')):
                    break
                previous=now
        except (OSError,Refuse):
            previous=None
        time.sleep(1)
    else:raise Refuse('NEW_SERVICE_GENERATION_NOT_VERIFIED')
    while time.monotonic()<deadline:
        try:return live(expect_new=expect_new)
        except (OSError,Refuse,KeyError,ValueError):
            time.sleep(1)
    raise Refuse('NEW_LOADED_KLIPPER_RUNTIME_NOT_VERIFIED')
def install():
    global LAST_RECEIPT
    need(inspect()['status']=='READY_FOR_SUPERVISED_FINAL_ONLY_SOURCE_INSTALL',
         'NOT_READY_OR_ALREADY_INSTALLED')
    sudo_auth()
    payload=downloads()
    old=files()
    need(all(x['blob']==x['old'] for x in old.values()),
         'SOURCE_CHANGED_BEFORE_BACKUP')
    live(expect_new=False)
    before=running()
    box=make_box()
    LAST_RECEIPT=str(box/'receipt.json')
    doc={'schema':SCHEMA,'candidate_revision':REV,
         'phase':'BACKUP_IN_PROGRESS','files':{}}
    for i,(source,dest,oldblob,newblob) in enumerate(SOURCES):
        entry=old[dest]
        doc['files'][dest]={
            'old_blob':entry['blob'],
            'new_blob':newblob,
            'sha256':sha(entry['data']) if entry['data'] is not None else None,
            'mode':entry['mode']}
        if entry['data'] is not None:
            atomic(box/('original_%d.py'%i),entry['data'],0o600)
    doc['phase']='BACKUP_COMPLETE';receipt(box,doc)
    try:
        live(expect_new=False)
        need(all(files()[d]['blob']==old[d]['blob'] for d in old),
             'SOURCE_CHANGED_DURING_PRIVATE_BACKUP')
        for source,dest,oldblob,newblob in SOURCES:
            entry=old[dest]
            atomic(BASE/'klipper'/dest,payload[dest],entry['mode'])
            need(blob(read(BASE/'klipper'/dest)[0])==newblob,
                 'CANDIDATE_SOURCE_INSTALL_HASH_MISMATCH')
        doc['phase']='NEW_SOURCES_WRITTEN';receipt(box,doc)
        restart(before,expect_new=True)
        doc['phase']='NEW_RUNTIME_VERIFIED';receipt(box,doc)
        return {'status':'NEW_RUNTIME_VERIFIED',
                'native_vaoc_active_print_qualified':False,
                'camera_motion_authorized':False,
                'physical_printer_tested':False,
                'receipt':str(box/'receipt.json')}
    except Exception as exc:
        doc['phase']='INSTALL_FAILED'
        doc['exception_type']=type(exc).__name__;receipt(box,doc)
        try:
            restore(box,doc)
            try:recovery_base=running()
            except Refuse:recovery_base=before
            restart(recovery_base,expect_new=False)
            doc['phase']='ORIGINAL_RUNTIME_VERIFIED';receipt(box,doc)
        except Exception:
            raise Refuse('INSTALL_REFUSED_RECOVERY_REQUIRES_PRIVATE_RECEIPT_REVIEW')
        raise Refuse('INSTALL_REFUSED_ORIGINAL_RUNTIME_RESTORED')
def rollback(path):
    box=Path(path).resolve().parent
    need(box.parent==BACKUPS and box.name.startswith(PREFIX) and
         not box.is_symlink(),'UNREVIEWED_RECEIPT_DIRECTORY')
    doc=json.loads(read(box/'receipt.json')[0])
    need(doc.get('schema')==SCHEMA and doc.get('candidate_revision')==REV
         and doc.get('phase') in ('NEW_RUNTIME_VERIFIED',
          'INSTALL_FAILED','BACKUP_COMPLETE','NEW_SOURCES_WRITTEN',
          'ORIGINAL_SOURCES_RESTORED'),
         'PRIVATE_RECEIPT_NOT_REVIEWED')
    # Never recover across a known active print.
    live(expect_new=True)
    sudo_auth()
    before=running()
    restore(box,doc)
    restart(before,expect_new=False)
    doc['phase']='ORIGINAL_RUNTIME_VERIFIED';receipt(box,doc)
    return {'status':'ORIGINAL_RUNTIME_VERIFIED',
            'files_restored':len(SOURCES)}
def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action',choices=('check','status','install','rollback'))
    ap.add_argument('--ack-idle-maintenance-window',action='store_true')
    ap.add_argument('--receipt')
    args=ap.parse_args()
    try:
        if args.action in ('check','status'):
            result=inspect()
        else:
            need(args.ack_idle_maintenance_window,
                 'OWNER_NO_NEW_PRINTS_ACK_REQUIRED')
            result=install() if args.action=='install' else rollback(
                args.receipt or '')
        print(json.dumps(result,sort_keys=True,indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({'status':'REFUSED',
          'reason_code':str(exc)[:125] if isinstance(exc,Refuse)
                        else type(exc).__name__,
          'private_receipt':LAST_RECEIPT,
          'camera_motion_authorized':False,
          'printer_print_authorized':False},indent=2))
        return 2
if __name__=='__main__':
    raise SystemExit(main())
,end)
         and re.search(r'(?m)^\s*_END_PRINT_PARK\s*
         'NATIVE_END_PRINT_PHASE_ORDER_NOT_REVIEWED')
    hand=status['auto_xy_ratos_handoff_rc16']
    need(all(hand.get(k) is True for k in (
           'enabled','armed','sd_api_guarded','resume_api_guarded'))
         and hand.get('busy') is False,
         'ORIGINAL_PROTECTED_HANDOFF_NOT_IDLE')
    pp=moon('/printer/objects/query?auto_xy_postprint_rc16'
            )['status']['auto_xy_postprint_rc16']
    need(pp.get('enabled') is True and
         pp.get('hook_installed') is True and
         pp.get('cancel_entry_guard_healthy') is True and
         pp.get('next_print_armed') is False and
         pp.get('active_postprint_session') is False and
         pp.get('owner_mechanical_clearance_ack') is False and
         pp.get('replaces_end_print') is False and
         pp.get('replaces_finish_gate') is False,
         'ORIGINAL_POSTPRINT_RUNTIME_NOT_IDLE_GUARDED')
    need(pp.get('terminal_position_proof')=='SIGNED_INLINE_ANCHOR_V2' and
         pp.get('printing_start_marker')=='AUTHENTICATED_PRINTING_BEGAN_V1',
         'EXACT_PR62_RUNTIME_NOT_ESTABLISHED')
    if expect_new:
        need(pp.get('postprint_measurement_type')=='ABSOLUTE_FINAL_XY_V1'
             and pp.get('original_end_hook_registered') is True
             and pp.get('native_vaoc_active_print_qualified') is False,
             'NEW_HOOK_RUNTIME_OR_DEFAULT_OFF_NOT_VERIFIED')
    need(status.get('print_stats',{}).get('state') in (
         'standby','complete','cancelled'),'PRINT_NOT_SAFELY_IDLE')
    need(status.get('virtual_sdcard',{}).get('is_active') is False,
         'ACTIVE_SD_FILE')
    need(status.get('gcode_macro _VAOC',{}).get('is_started') is False,
         'NATIVE_VAOC_ACTIVE')
    flags=status.get('save_variables',{}).get('variables',{})
    need(all(flags.get(k) in (None,False,0,'0') for k in (
         'auto_xy_v2_fault','auto_xy_v2_in_progress')),
         'AUTOXY_SAVED_FAULT_OR_PROGRESS')
    return {'status':'FINAL_ONLY_NATIVE_HOOK_IDLE_GUARDED'
                     if expect_new else 'ORIGINAL_PR62_IDLE_GUARDED'}
def files():
    safedir(BASE);safedir(BASE/'klipper');safedir(BASE/'workers')
    need(blob(read(BASE/'klipper/auto_xy_ratos_handoff_rc16.py')[0])
         in HANDOFF_BLOBS,'ORIGINAL_PROTECTED_HANDOFF_SOURCE_UNKNOWN')
    need(blob(read(BASE/'workers/rc16_postprint_terminal_lab.py')[0])
         ==WORKER_BLOB,'ORIGINAL_SIGNED_FILE_WORKER_CHANGED')
    out={}
    for source,dest,old,new in SOURCES:
        path=BASE/'klipper'/dest
        exists=path.exists() or path.is_symlink()
        if exists:
            data,mode=read(path)
            present=blob(data)
        else:
            data=None;mode=0o644;present=None
        need(present in (old,new),'UNKNOWN_OWNER_MODIFIED_POSTPRINT_SOURCE')
        out[dest]={'path':path,'source':source,'old':old,'new':new,
                   'data':data,'mode':mode,'blob':present}
    return out
def inspect():
    old=files()
    need(all(x['blob']==x['old'] for x in old.values()) or
         all(x['blob']==x['new'] for x in old.values()),
         'PARTIAL_SOURCE_STATE_REFUSED')
    new=all(x['blob']==x['new'] for x in old.values())
    state=live(expect_new=new)
    service=running()
    return {'status':'FINAL_ONLY_CODE_INSTALLED_DEFAULT_OFF' if new
            else 'READY_FOR_SUPERVISED_FINAL_ONLY_SOURCE_INSTALL',
            'files':len(SOURCES),'changes_made':False,
            'runtime':state['status'],'service_active':bool(service),
            'camera_motion_qualified':False,
            'print_authorized':False}
def downloads():
    payload={}
    for source,dest,old,new in SOURCES:
        with urlopen('https://raw.githubusercontent.com/'+REPO+'/'+REV+
                     '/'+source,timeout=20) as r:
            buf=r.read(MAX+1)
        need(0<len(buf)<=MAX and blob(buf)==new,
             'CANDIDATE_SOURCE_HASH_REFUSED')
        payload[dest]=buf
    return payload
def receipt(box,doc):
    atomic(box/'receipt.json',
           json.dumps(doc,sort_keys=True,indent=2).encode('ascii'),0o600)
def make_box():
    safedir(BACKUPS)
    path=BACKUPS/(PREFIX+datetime.now(timezone.utc).strftime(
        '%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(6))
    path.mkdir(mode=0o700)
    os.chmod(path,0o700)
    parent_sync(path)
    return path
def restore(box,doc):
    originals={}
    for i,(source,dest,old,new) in enumerate(SOURCES):
        entry=doc['files'][dest]
        original_blob=entry['old_blob']
        if old is None:
            need(original_blob is None,'CORRUPT_MISSING_SOURCE_RECORD')
            original=None
        else:
            original,_=read(box/('original_%d.py'%i))
            need(blob(original)==original_blob==old and
                 sha(original)==entry['sha256'],
                 'PRIVATE_BACKUP_CORRUPTED')
        path=BASE/'klipper'/dest
        if path.exists() or path.is_symlink():
            current,mode=read(path)
            need(blob(current) in (original_blob,new) and
                 mode==entry['mode'],
                 'OWNER_EDIT_OR_SOURCE_MODE_REFUSED')
        else:
            need(original_blob is None,'ORIGINAL_SOURCE_DISAPPEARED')
        originals[dest]=original
    for source,dest,old,new in SOURCES:
        path=BASE/'klipper'/dest
        data=originals[dest]
        if data is None:
            if path.exists():
                path.unlink()
                parent_sync(path)
        elif not path.exists() or blob(read(path)[0])!=old:
            atomic(path,data,doc['files'][dest]['mode'])
        need((not path.exists()) if old is None else
             blob(read(path)[0])==old,'ORIGINAL_RESTORE_FAILED')
    doc['phase']='ORIGINAL_SOURCES_RESTORED'
    receipt(box,doc)
def restart(before,expect_new):
    sudo=shutil.which('sudo');ctl=shutil.which('systemctl')
    need(bool(sudo and ctl),'SYSTEMD_OR_SUDO_UNAVAILABLE')
    p=subprocess.run([sudo,ctl,'restart','klipper'],
           stdin=None,stdout=None,stderr=None,check=False,timeout=120)
    need(p.returncode==0,'KLIPPER_RESTART_NONZERO')
    deadline=time.monotonic()+95
    previous=None
    while time.monotonic()<deadline:
        try:
            now=running()
            if generation_changed(before,now):
                if (previous is not None and
                    previous.get('InvocationID')==now.get('InvocationID') and
                    previous.get('MainPID')==now.get('MainPID')):
                    break
                previous=now
        except (OSError,Refuse):
            previous=None
        time.sleep(1)
    else:raise Refuse('NEW_SERVICE_GENERATION_NOT_VERIFIED')
    while time.monotonic()<deadline:
        try:return live(expect_new=expect_new)
        except (OSError,Refuse,KeyError,ValueError):
            time.sleep(1)
    raise Refuse('NEW_LOADED_KLIPPER_RUNTIME_NOT_VERIFIED')
def install():
    global LAST_RECEIPT
    need(inspect()['status']=='READY_FOR_SUPERVISED_FINAL_ONLY_SOURCE_INSTALL',
         'NOT_READY_OR_ALREADY_INSTALLED')
    sudo_auth()
    payload=downloads()
    old=files()
    need(all(x['blob']==x['old'] for x in old.values()),
         'SOURCE_CHANGED_BEFORE_BACKUP')
    live(expect_new=False)
    before=running()
    box=make_box()
    LAST_RECEIPT=str(box/'receipt.json')
    doc={'schema':SCHEMA,'candidate_revision':REV,
         'phase':'BACKUP_IN_PROGRESS','files':{}}
    for i,(source,dest,oldblob,newblob) in enumerate(SOURCES):
        entry=old[dest]
        doc['files'][dest]={
            'old_blob':entry['blob'],
            'new_blob':newblob,
            'sha256':sha(entry['data']) if entry['data'] is not None else None,
            'mode':entry['mode']}
        if entry['data'] is not None:
            atomic(box/('original_%d.py'%i),entry['data'],0o600)
    doc['phase']='BACKUP_COMPLETE';receipt(box,doc)
    try:
        live(expect_new=False)
        need(all(files()[d]['blob']==old[d]['blob'] for d in old),
             'SOURCE_CHANGED_DURING_PRIVATE_BACKUP')
        for source,dest,oldblob,newblob in SOURCES:
            entry=old[dest]
            atomic(BASE/'klipper'/dest,payload[dest],entry['mode'])
            need(blob(read(BASE/'klipper'/dest)[0])==newblob,
                 'CANDIDATE_SOURCE_INSTALL_HASH_MISMATCH')
        doc['phase']='NEW_SOURCES_WRITTEN';receipt(box,doc)
        restart(before,expect_new=True)
        doc['phase']='NEW_RUNTIME_VERIFIED';receipt(box,doc)
        return {'status':'NEW_RUNTIME_VERIFIED',
                'native_vaoc_active_print_qualified':False,
                'camera_motion_authorized':False,
                'physical_printer_tested':False,
                'receipt':str(box/'receipt.json')}
    except Exception as exc:
        doc['phase']='INSTALL_FAILED'
        doc['exception_type']=type(exc).__name__;receipt(box,doc)
        try:
            restore(box,doc)
            try:recovery_base=running()
            except Refuse:recovery_base=before
            restart(recovery_base,expect_new=False)
            doc['phase']='ORIGINAL_RUNTIME_VERIFIED';receipt(box,doc)
        except Exception:
            raise Refuse('INSTALL_REFUSED_RECOVERY_REQUIRES_PRIVATE_RECEIPT_REVIEW')
        raise Refuse('INSTALL_REFUSED_ORIGINAL_RUNTIME_RESTORED')
def rollback(path):
    box=Path(path).resolve().parent
    need(box.parent==BACKUPS and box.name.startswith(PREFIX) and
         not box.is_symlink(),'UNREVIEWED_RECEIPT_DIRECTORY')
    doc=json.loads(read(box/'receipt.json')[0])
    need(doc.get('schema')==SCHEMA and doc.get('candidate_revision')==REV
         and doc.get('phase') in ('NEW_RUNTIME_VERIFIED',
          'INSTALL_FAILED','BACKUP_COMPLETE','NEW_SOURCES_WRITTEN',
          'ORIGINAL_SOURCES_RESTORED'),
         'PRIVATE_RECEIPT_NOT_REVIEWED')
    # Never recover across a known active print.
    live(expect_new=True)
    sudo_auth()
    before=running()
    restore(box,doc)
    restart(before,expect_new=False)
    doc['phase']='ORIGINAL_RUNTIME_VERIFIED';receipt(box,doc)
    return {'status':'ORIGINAL_RUNTIME_VERIFIED',
            'files_restored':len(SOURCES)}
def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action',choices=('check','status','install','rollback'))
    ap.add_argument('--ack-idle-maintenance-window',action='store_true')
    ap.add_argument('--receipt')
    args=ap.parse_args()
    try:
        if args.action in ('check','status'):
            result=inspect()
        else:
            need(args.ack_idle_maintenance_window,
                 'OWNER_NO_NEW_PRINTS_ACK_REQUIRED')
            result=install() if args.action=='install' else rollback(
                args.receipt or '')
        print(json.dumps(result,sort_keys=True,indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({'status':'REFUSED',
          'reason_code':str(exc)[:125] if isinstance(exc,Refuse)
                        else type(exc).__name__,
          'private_receipt':LAST_RECEIPT,
          'camera_motion_authorized':False,
          'printer_print_authorized':False},indent=2))
        return 2
if __name__=='__main__':
    raise SystemExit(main())
,end)
         and re.search(r'(?m)^\s*M84\s*
         'NATIVE_END_PRINT_PHASE_ORDER_NOT_REVIEWED')
    hand=status['auto_xy_ratos_handoff_rc16']
    need(all(hand.get(k) is True for k in (
           'enabled','armed','sd_api_guarded','resume_api_guarded'))
         and hand.get('busy') is False,
         'ORIGINAL_PROTECTED_HANDOFF_NOT_IDLE')
    pp=moon('/printer/objects/query?auto_xy_postprint_rc16'
            )['status']['auto_xy_postprint_rc16']
    need(pp.get('enabled') is True and
         pp.get('hook_installed') is True and
         pp.get('cancel_entry_guard_healthy') is True and
         pp.get('next_print_armed') is False and
         pp.get('active_postprint_session') is False and
         pp.get('owner_mechanical_clearance_ack') is False and
         pp.get('replaces_end_print') is False and
         pp.get('replaces_finish_gate') is False,
         'ORIGINAL_POSTPRINT_RUNTIME_NOT_IDLE_GUARDED')
    need(pp.get('terminal_position_proof')=='SIGNED_INLINE_ANCHOR_V2' and
         pp.get('printing_start_marker')=='AUTHENTICATED_PRINTING_BEGAN_V1',
         'EXACT_PR62_RUNTIME_NOT_ESTABLISHED')
    if expect_new:
        need(pp.get('postprint_measurement_type')=='ABSOLUTE_FINAL_XY_V1'
             and pp.get('original_end_hook_registered') is True
             and pp.get('native_vaoc_active_print_qualified') is False,
             'NEW_HOOK_RUNTIME_OR_DEFAULT_OFF_NOT_VERIFIED')
    need(status.get('print_stats',{}).get('state') in (
         'standby','complete','cancelled'),'PRINT_NOT_SAFELY_IDLE')
    need(status.get('virtual_sdcard',{}).get('is_active') is False,
         'ACTIVE_SD_FILE')
    need(status.get('gcode_macro _VAOC',{}).get('is_started') is False,
         'NATIVE_VAOC_ACTIVE')
    flags=status.get('save_variables',{}).get('variables',{})
    need(all(flags.get(k) in (None,False,0,'0') for k in (
         'auto_xy_v2_fault','auto_xy_v2_in_progress')),
         'AUTOXY_SAVED_FAULT_OR_PROGRESS')
    return {'status':'FINAL_ONLY_NATIVE_HOOK_IDLE_GUARDED'
                     if expect_new else 'ORIGINAL_PR62_IDLE_GUARDED'}
def files():
    safedir(BASE);safedir(BASE/'klipper');safedir(BASE/'workers')
    need(blob(read(BASE/'klipper/auto_xy_ratos_handoff_rc16.py')[0])
         in HANDOFF_BLOBS,'ORIGINAL_PROTECTED_HANDOFF_SOURCE_UNKNOWN')
    need(blob(read(BASE/'workers/rc16_postprint_terminal_lab.py')[0])
         ==WORKER_BLOB,'ORIGINAL_SIGNED_FILE_WORKER_CHANGED')
    out={}
    for source,dest,old,new in SOURCES:
        path=BASE/'klipper'/dest
        exists=path.exists() or path.is_symlink()
        if exists:
            data,mode=read(path)
            present=blob(data)
        else:
            data=None;mode=0o644;present=None
        need(present in (old,new),'UNKNOWN_OWNER_MODIFIED_POSTPRINT_SOURCE')
        out[dest]={'path':path,'source':source,'old':old,'new':new,
                   'data':data,'mode':mode,'blob':present}
    return out
def inspect():
    old=files()
    need(all(x['blob']==x['old'] for x in old.values()) or
         all(x['blob']==x['new'] for x in old.values()),
         'PARTIAL_SOURCE_STATE_REFUSED')
    new=all(x['blob']==x['new'] for x in old.values())
    state=live(expect_new=new)
    service=running()
    return {'status':'FINAL_ONLY_CODE_INSTALLED_DEFAULT_OFF' if new
            else 'READY_FOR_SUPERVISED_FINAL_ONLY_SOURCE_INSTALL',
            'files':len(SOURCES),'changes_made':False,
            'runtime':state['status'],'service_active':bool(service),
            'camera_motion_qualified':False,
            'print_authorized':False}
def downloads():
    payload={}
    for source,dest,old,new in SOURCES:
        with urlopen('https://raw.githubusercontent.com/'+REPO+'/'+REV+
                     '/'+source,timeout=20) as r:
            buf=r.read(MAX+1)
        need(0<len(buf)<=MAX and blob(buf)==new,
             'CANDIDATE_SOURCE_HASH_REFUSED')
        payload[dest]=buf
    return payload
def receipt(box,doc):
    atomic(box/'receipt.json',
           json.dumps(doc,sort_keys=True,indent=2).encode('ascii'),0o600)
def make_box():
    safedir(BACKUPS)
    path=BACKUPS/(PREFIX+datetime.now(timezone.utc).strftime(
        '%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(6))
    path.mkdir(mode=0o700)
    os.chmod(path,0o700)
    parent_sync(path)
    return path
def restore(box,doc):
    originals={}
    for i,(source,dest,old,new) in enumerate(SOURCES):
        entry=doc['files'][dest]
        original_blob=entry['old_blob']
        if old is None:
            need(original_blob is None,'CORRUPT_MISSING_SOURCE_RECORD')
            original=None
        else:
            original,_=read(box/('original_%d.py'%i))
            need(blob(original)==original_blob==old and
                 sha(original)==entry['sha256'],
                 'PRIVATE_BACKUP_CORRUPTED')
        path=BASE/'klipper'/dest
        if path.exists() or path.is_symlink():
            current,mode=read(path)
            need(blob(current) in (original_blob,new) and
                 mode==entry['mode'],
                 'OWNER_EDIT_OR_SOURCE_MODE_REFUSED')
        else:
            need(original_blob is None,'ORIGINAL_SOURCE_DISAPPEARED')
        originals[dest]=original
    for source,dest,old,new in SOURCES:
        path=BASE/'klipper'/dest
        data=originals[dest]
        if data is None:
            if path.exists():
                path.unlink()
                parent_sync(path)
        elif not path.exists() or blob(read(path)[0])!=old:
            atomic(path,data,doc['files'][dest]['mode'])
        need((not path.exists()) if old is None else
             blob(read(path)[0])==old,'ORIGINAL_RESTORE_FAILED')
    doc['phase']='ORIGINAL_SOURCES_RESTORED'
    receipt(box,doc)
def restart(before,expect_new):
    sudo=shutil.which('sudo');ctl=shutil.which('systemctl')
    need(bool(sudo and ctl),'SYSTEMD_OR_SUDO_UNAVAILABLE')
    p=subprocess.run([sudo,ctl,'restart','klipper'],
           stdin=None,stdout=None,stderr=None,check=False,timeout=120)
    need(p.returncode==0,'KLIPPER_RESTART_NONZERO')
    deadline=time.monotonic()+95
    previous=None
    while time.monotonic()<deadline:
        try:
            now=running()
            if generation_changed(before,now):
                if (previous is not None and
                    previous.get('InvocationID')==now.get('InvocationID') and
                    previous.get('MainPID')==now.get('MainPID')):
                    break
                previous=now
        except (OSError,Refuse):
            previous=None
        time.sleep(1)
    else:raise Refuse('NEW_SERVICE_GENERATION_NOT_VERIFIED')
    while time.monotonic()<deadline:
        try:return live(expect_new=expect_new)
        except (OSError,Refuse,KeyError,ValueError):
            time.sleep(1)
    raise Refuse('NEW_LOADED_KLIPPER_RUNTIME_NOT_VERIFIED')
def install():
    global LAST_RECEIPT
    need(inspect()['status']=='READY_FOR_SUPERVISED_FINAL_ONLY_SOURCE_INSTALL',
         'NOT_READY_OR_ALREADY_INSTALLED')
    sudo_auth()
    payload=downloads()
    old=files()
    need(all(x['blob']==x['old'] for x in old.values()),
         'SOURCE_CHANGED_BEFORE_BACKUP')
    live(expect_new=False)
    before=running()
    box=make_box()
    LAST_RECEIPT=str(box/'receipt.json')
    doc={'schema':SCHEMA,'candidate_revision':REV,
         'phase':'BACKUP_IN_PROGRESS','files':{}}
    for i,(source,dest,oldblob,newblob) in enumerate(SOURCES):
        entry=old[dest]
        doc['files'][dest]={
            'old_blob':entry['blob'],
            'new_blob':newblob,
            'sha256':sha(entry['data']) if entry['data'] is not None else None,
            'mode':entry['mode']}
        if entry['data'] is not None:
            atomic(box/('original_%d.py'%i),entry['data'],0o600)
    doc['phase']='BACKUP_COMPLETE';receipt(box,doc)
    try:
        live(expect_new=False)
        need(all(files()[d]['blob']==old[d]['blob'] for d in old),
             'SOURCE_CHANGED_DURING_PRIVATE_BACKUP')
        for source,dest,oldblob,newblob in SOURCES:
            entry=old[dest]
            atomic(BASE/'klipper'/dest,payload[dest],entry['mode'])
            need(blob(read(BASE/'klipper'/dest)[0])==newblob,
                 'CANDIDATE_SOURCE_INSTALL_HASH_MISMATCH')
        doc['phase']='NEW_SOURCES_WRITTEN';receipt(box,doc)
        restart(before,expect_new=True)
        doc['phase']='NEW_RUNTIME_VERIFIED';receipt(box,doc)
        return {'status':'NEW_RUNTIME_VERIFIED',
                'native_vaoc_active_print_qualified':False,
                'camera_motion_authorized':False,
                'physical_printer_tested':False,
                'receipt':str(box/'receipt.json')}
    except Exception as exc:
        doc['phase']='INSTALL_FAILED'
        doc['exception_type']=type(exc).__name__;receipt(box,doc)
        try:
            restore(box,doc)
            try:recovery_base=running()
            except Refuse:recovery_base=before
            restart(recovery_base,expect_new=False)
            doc['phase']='ORIGINAL_RUNTIME_VERIFIED';receipt(box,doc)
        except Exception:
            raise Refuse('INSTALL_REFUSED_RECOVERY_REQUIRES_PRIVATE_RECEIPT_REVIEW')
        raise Refuse('INSTALL_REFUSED_ORIGINAL_RUNTIME_RESTORED')
def rollback(path):
    box=Path(path).resolve().parent
    need(box.parent==BACKUPS and box.name.startswith(PREFIX) and
         not box.is_symlink(),'UNREVIEWED_RECEIPT_DIRECTORY')
    doc=json.loads(read(box/'receipt.json')[0])
    need(doc.get('schema')==SCHEMA and doc.get('candidate_revision')==REV
         and doc.get('phase') in ('NEW_RUNTIME_VERIFIED',
          'INSTALL_FAILED','BACKUP_COMPLETE','NEW_SOURCES_WRITTEN',
          'ORIGINAL_SOURCES_RESTORED'),
         'PRIVATE_RECEIPT_NOT_REVIEWED')
    # Never recover across a known active print.
    live(expect_new=True)
    sudo_auth()
    before=running()
    restore(box,doc)
    restart(before,expect_new=False)
    doc['phase']='ORIGINAL_RUNTIME_VERIFIED';receipt(box,doc)
    return {'status':'ORIGINAL_RUNTIME_VERIFIED',
            'files_restored':len(SOURCES)}
def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action',choices=('check','status','install','rollback'))
    ap.add_argument('--ack-idle-maintenance-window',action='store_true')
    ap.add_argument('--receipt')
    args=ap.parse_args()
    try:
        if args.action in ('check','status'):
            result=inspect()
        else:
            need(args.ack_idle_maintenance_window,
                 'OWNER_NO_NEW_PRINTS_ACK_REQUIRED')
            result=install() if args.action=='install' else rollback(
                args.receipt or '')
        print(json.dumps(result,sort_keys=True,indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({'status':'REFUSED',
          'reason_code':str(exc)[:125] if isinstance(exc,Refuse)
                        else type(exc).__name__,
          'private_receipt':LAST_RECEIPT,
          'camera_motion_authorized':False,
          'printer_print_authorized':False},indent=2))
        return 2
if __name__=='__main__':
    raise SystemExit(main())
,end)
         and end.index('_USER_END_PRINT_PARK')<
             re.search(r'(?m)^\s*_END_PRINT_PARK\s*
         'NATIVE_END_PRINT_PHASE_ORDER_NOT_REVIEWED')
    hand=status['auto_xy_ratos_handoff_rc16']
    need(all(hand.get(k) is True for k in (
           'enabled','armed','sd_api_guarded','resume_api_guarded'))
         and hand.get('busy') is False,
         'ORIGINAL_PROTECTED_HANDOFF_NOT_IDLE')
    pp=moon('/printer/objects/query?auto_xy_postprint_rc16'
            )['status']['auto_xy_postprint_rc16']
    need(pp.get('enabled') is True and
         pp.get('hook_installed') is True and
         pp.get('cancel_entry_guard_healthy') is True and
         pp.get('next_print_armed') is False and
         pp.get('active_postprint_session') is False and
         pp.get('owner_mechanical_clearance_ack') is False and
         pp.get('replaces_end_print') is False and
         pp.get('replaces_finish_gate') is False,
         'ORIGINAL_POSTPRINT_RUNTIME_NOT_IDLE_GUARDED')
    need(pp.get('terminal_position_proof')=='SIGNED_INLINE_ANCHOR_V2' and
         pp.get('printing_start_marker')=='AUTHENTICATED_PRINTING_BEGAN_V1',
         'EXACT_PR62_RUNTIME_NOT_ESTABLISHED')
    if expect_new:
        need(pp.get('postprint_measurement_type')=='ABSOLUTE_FINAL_XY_V1'
             and pp.get('original_end_hook_registered') is True
             and pp.get('native_vaoc_active_print_qualified') is False,
             'NEW_HOOK_RUNTIME_OR_DEFAULT_OFF_NOT_VERIFIED')
    need(status.get('print_stats',{}).get('state') in (
         'standby','complete','cancelled'),'PRINT_NOT_SAFELY_IDLE')
    need(status.get('virtual_sdcard',{}).get('is_active') is False,
         'ACTIVE_SD_FILE')
    need(status.get('gcode_macro _VAOC',{}).get('is_started') is False,
         'NATIVE_VAOC_ACTIVE')
    flags=status.get('save_variables',{}).get('variables',{})
    need(all(flags.get(k) in (None,False,0,'0') for k in (
         'auto_xy_v2_fault','auto_xy_v2_in_progress')),
         'AUTOXY_SAVED_FAULT_OR_PROGRESS')
    return {'status':'FINAL_ONLY_NATIVE_HOOK_IDLE_GUARDED'
                     if expect_new else 'ORIGINAL_PR62_IDLE_GUARDED'}
def files():
    safedir(BASE);safedir(BASE/'klipper');safedir(BASE/'workers')
    need(blob(read(BASE/'klipper/auto_xy_ratos_handoff_rc16.py')[0])
         in HANDOFF_BLOBS,'ORIGINAL_PROTECTED_HANDOFF_SOURCE_UNKNOWN')
    need(blob(read(BASE/'workers/rc16_postprint_terminal_lab.py')[0])
         ==WORKER_BLOB,'ORIGINAL_SIGNED_FILE_WORKER_CHANGED')
    out={}
    for source,dest,old,new in SOURCES:
        path=BASE/'klipper'/dest
        exists=path.exists() or path.is_symlink()
        if exists:
            data,mode=read(path)
            present=blob(data)
        else:
            data=None;mode=0o644;present=None
        need(present in (old,new),'UNKNOWN_OWNER_MODIFIED_POSTPRINT_SOURCE')
        out[dest]={'path':path,'source':source,'old':old,'new':new,
                   'data':data,'mode':mode,'blob':present}
    return out
def inspect():
    old=files()
    need(all(x['blob']==x['old'] for x in old.values()) or
         all(x['blob']==x['new'] for x in old.values()),
         'PARTIAL_SOURCE_STATE_REFUSED')
    new=all(x['blob']==x['new'] for x in old.values())
    state=live(expect_new=new)
    service=running()
    return {'status':'FINAL_ONLY_CODE_INSTALLED_DEFAULT_OFF' if new
            else 'READY_FOR_SUPERVISED_FINAL_ONLY_SOURCE_INSTALL',
            'files':len(SOURCES),'changes_made':False,
            'runtime':state['status'],'service_active':bool(service),
            'camera_motion_qualified':False,
            'print_authorized':False}
def downloads():
    payload={}
    for source,dest,old,new in SOURCES:
        with urlopen('https://raw.githubusercontent.com/'+REPO+'/'+REV+
                     '/'+source,timeout=20) as r:
            buf=r.read(MAX+1)
        need(0<len(buf)<=MAX and blob(buf)==new,
             'CANDIDATE_SOURCE_HASH_REFUSED')
        payload[dest]=buf
    return payload
def receipt(box,doc):
    atomic(box/'receipt.json',
           json.dumps(doc,sort_keys=True,indent=2).encode('ascii'),0o600)
def make_box():
    safedir(BACKUPS)
    path=BACKUPS/(PREFIX+datetime.now(timezone.utc).strftime(
        '%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(6))
    path.mkdir(mode=0o700)
    os.chmod(path,0o700)
    parent_sync(path)
    return path
def restore(box,doc):
    originals={}
    for i,(source,dest,old,new) in enumerate(SOURCES):
        entry=doc['files'][dest]
        original_blob=entry['old_blob']
        if old is None:
            need(original_blob is None,'CORRUPT_MISSING_SOURCE_RECORD')
            original=None
        else:
            original,_=read(box/('original_%d.py'%i))
            need(blob(original)==original_blob==old and
                 sha(original)==entry['sha256'],
                 'PRIVATE_BACKUP_CORRUPTED')
        path=BASE/'klipper'/dest
        if path.exists() or path.is_symlink():
            current,mode=read(path)
            need(blob(current) in (original_blob,new) and
                 mode==entry['mode'],
                 'OWNER_EDIT_OR_SOURCE_MODE_REFUSED')
        else:
            need(original_blob is None,'ORIGINAL_SOURCE_DISAPPEARED')
        originals[dest]=original
    for source,dest,old,new in SOURCES:
        path=BASE/'klipper'/dest
        data=originals[dest]
        if data is None:
            if path.exists():
                path.unlink()
                parent_sync(path)
        elif not path.exists() or blob(read(path)[0])!=old:
            atomic(path,data,doc['files'][dest]['mode'])
        need((not path.exists()) if old is None else
             blob(read(path)[0])==old,'ORIGINAL_RESTORE_FAILED')
    doc['phase']='ORIGINAL_SOURCES_RESTORED'
    receipt(box,doc)
def restart(before,expect_new):
    sudo=shutil.which('sudo');ctl=shutil.which('systemctl')
    need(bool(sudo and ctl),'SYSTEMD_OR_SUDO_UNAVAILABLE')
    p=subprocess.run([sudo,ctl,'restart','klipper'],
           stdin=None,stdout=None,stderr=None,check=False,timeout=120)
    need(p.returncode==0,'KLIPPER_RESTART_NONZERO')
    deadline=time.monotonic()+95
    previous=None
    while time.monotonic()<deadline:
        try:
            now=running()
            if generation_changed(before,now):
                if (previous is not None and
                    previous.get('InvocationID')==now.get('InvocationID') and
                    previous.get('MainPID')==now.get('MainPID')):
                    break
                previous=now
        except (OSError,Refuse):
            previous=None
        time.sleep(1)
    else:raise Refuse('NEW_SERVICE_GENERATION_NOT_VERIFIED')
    while time.monotonic()<deadline:
        try:return live(expect_new=expect_new)
        except (OSError,Refuse,KeyError,ValueError):
            time.sleep(1)
    raise Refuse('NEW_LOADED_KLIPPER_RUNTIME_NOT_VERIFIED')
def install():
    global LAST_RECEIPT
    need(inspect()['status']=='READY_FOR_SUPERVISED_FINAL_ONLY_SOURCE_INSTALL',
         'NOT_READY_OR_ALREADY_INSTALLED')
    sudo_auth()
    payload=downloads()
    old=files()
    need(all(x['blob']==x['old'] for x in old.values()),
         'SOURCE_CHANGED_BEFORE_BACKUP')
    live(expect_new=False)
    before=running()
    box=make_box()
    LAST_RECEIPT=str(box/'receipt.json')
    doc={'schema':SCHEMA,'candidate_revision':REV,
         'phase':'BACKUP_IN_PROGRESS','files':{}}
    for i,(source,dest,oldblob,newblob) in enumerate(SOURCES):
        entry=old[dest]
        doc['files'][dest]={
            'old_blob':entry['blob'],
            'new_blob':newblob,
            'sha256':sha(entry['data']) if entry['data'] is not None else None,
            'mode':entry['mode']}
        if entry['data'] is not None:
            atomic(box/('original_%d.py'%i),entry['data'],0o600)
    doc['phase']='BACKUP_COMPLETE';receipt(box,doc)
    try:
        live(expect_new=False)
        need(all(files()[d]['blob']==old[d]['blob'] for d in old),
             'SOURCE_CHANGED_DURING_PRIVATE_BACKUP')
        for source,dest,oldblob,newblob in SOURCES:
            entry=old[dest]
            atomic(BASE/'klipper'/dest,payload[dest],entry['mode'])
            need(blob(read(BASE/'klipper'/dest)[0])==newblob,
                 'CANDIDATE_SOURCE_INSTALL_HASH_MISMATCH')
        doc['phase']='NEW_SOURCES_WRITTEN';receipt(box,doc)
        restart(before,expect_new=True)
        doc['phase']='NEW_RUNTIME_VERIFIED';receipt(box,doc)
        return {'status':'NEW_RUNTIME_VERIFIED',
                'native_vaoc_active_print_qualified':False,
                'camera_motion_authorized':False,
                'physical_printer_tested':False,
                'receipt':str(box/'receipt.json')}
    except Exception as exc:
        doc['phase']='INSTALL_FAILED'
        doc['exception_type']=type(exc).__name__;receipt(box,doc)
        try:
            restore(box,doc)
            try:recovery_base=running()
            except Refuse:recovery_base=before
            restart(recovery_base,expect_new=False)
            doc['phase']='ORIGINAL_RUNTIME_VERIFIED';receipt(box,doc)
        except Exception:
            raise Refuse('INSTALL_REFUSED_RECOVERY_REQUIRES_PRIVATE_RECEIPT_REVIEW')
        raise Refuse('INSTALL_REFUSED_ORIGINAL_RUNTIME_RESTORED')
def rollback(path):
    box=Path(path).resolve().parent
    need(box.parent==BACKUPS and box.name.startswith(PREFIX) and
         not box.is_symlink(),'UNREVIEWED_RECEIPT_DIRECTORY')
    doc=json.loads(read(box/'receipt.json')[0])
    need(doc.get('schema')==SCHEMA and doc.get('candidate_revision')==REV
         and doc.get('phase') in ('NEW_RUNTIME_VERIFIED',
          'INSTALL_FAILED','BACKUP_COMPLETE','NEW_SOURCES_WRITTEN',
          'ORIGINAL_SOURCES_RESTORED'),
         'PRIVATE_RECEIPT_NOT_REVIEWED')
    # Never recover across a known active print.
    live(expect_new=True)
    sudo_auth()
    before=running()
    restore(box,doc)
    restart(before,expect_new=False)
    doc['phase']='ORIGINAL_RUNTIME_VERIFIED';receipt(box,doc)
    return {'status':'ORIGINAL_RUNTIME_VERIFIED',
            'files_restored':len(SOURCES)}
def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action',choices=('check','status','install','rollback'))
    ap.add_argument('--ack-idle-maintenance-window',action='store_true')
    ap.add_argument('--receipt')
    args=ap.parse_args()
    try:
        if args.action in ('check','status'):
            result=inspect()
        else:
            need(args.ack_idle_maintenance_window,
                 'OWNER_NO_NEW_PRINTS_ACK_REQUIRED')
            result=install() if args.action=='install' else rollback(
                args.receipt or '')
        print(json.dumps(result,sort_keys=True,indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({'status':'REFUSED',
          'reason_code':str(exc)[:125] if isinstance(exc,Refuse)
                        else type(exc).__name__,
          'private_receipt':LAST_RECEIPT,
          'camera_motion_authorized':False,
          'printer_print_authorized':False},indent=2))
        return 2
if __name__=='__main__':
    raise SystemExit(main())
,end).start()
         and re.search(r'(?m)^\s*_END_PRINT_PARK\s*
         'NATIVE_END_PRINT_PHASE_ORDER_NOT_REVIEWED')
    hand=status['auto_xy_ratos_handoff_rc16']
    need(all(hand.get(k) is True for k in (
           'enabled','armed','sd_api_guarded','resume_api_guarded'))
         and hand.get('busy') is False,
         'ORIGINAL_PROTECTED_HANDOFF_NOT_IDLE')
    pp=moon('/printer/objects/query?auto_xy_postprint_rc16'
            )['status']['auto_xy_postprint_rc16']
    need(pp.get('enabled') is True and
         pp.get('hook_installed') is True and
         pp.get('cancel_entry_guard_healthy') is True and
         pp.get('next_print_armed') is False and
         pp.get('active_postprint_session') is False and
         pp.get('owner_mechanical_clearance_ack') is False and
         pp.get('replaces_end_print') is False and
         pp.get('replaces_finish_gate') is False,
         'ORIGINAL_POSTPRINT_RUNTIME_NOT_IDLE_GUARDED')
    need(pp.get('terminal_position_proof')=='SIGNED_INLINE_ANCHOR_V2' and
         pp.get('printing_start_marker')=='AUTHENTICATED_PRINTING_BEGAN_V1',
         'EXACT_PR62_RUNTIME_NOT_ESTABLISHED')
    if expect_new:
        need(pp.get('postprint_measurement_type')=='ABSOLUTE_FINAL_XY_V1'
             and pp.get('original_end_hook_registered') is True
             and pp.get('native_vaoc_active_print_qualified') is False,
             'NEW_HOOK_RUNTIME_OR_DEFAULT_OFF_NOT_VERIFIED')
    need(status.get('print_stats',{}).get('state') in (
         'standby','complete','cancelled'),'PRINT_NOT_SAFELY_IDLE')
    need(status.get('virtual_sdcard',{}).get('is_active') is False,
         'ACTIVE_SD_FILE')
    need(status.get('gcode_macro _VAOC',{}).get('is_started') is False,
         'NATIVE_VAOC_ACTIVE')
    flags=status.get('save_variables',{}).get('variables',{})
    need(all(flags.get(k) in (None,False,0,'0') for k in (
         'auto_xy_v2_fault','auto_xy_v2_in_progress')),
         'AUTOXY_SAVED_FAULT_OR_PROGRESS')
    return {'status':'FINAL_ONLY_NATIVE_HOOK_IDLE_GUARDED'
                     if expect_new else 'ORIGINAL_PR62_IDLE_GUARDED'}
def files():
    safedir(BASE);safedir(BASE/'klipper');safedir(BASE/'workers')
    need(blob(read(BASE/'klipper/auto_xy_ratos_handoff_rc16.py')[0])
         in HANDOFF_BLOBS,'ORIGINAL_PROTECTED_HANDOFF_SOURCE_UNKNOWN')
    need(blob(read(BASE/'workers/rc16_postprint_terminal_lab.py')[0])
         ==WORKER_BLOB,'ORIGINAL_SIGNED_FILE_WORKER_CHANGED')
    out={}
    for source,dest,old,new in SOURCES:
        path=BASE/'klipper'/dest
        exists=path.exists() or path.is_symlink()
        if exists:
            data,mode=read(path)
            present=blob(data)
        else:
            data=None;mode=0o644;present=None
        need(present in (old,new),'UNKNOWN_OWNER_MODIFIED_POSTPRINT_SOURCE')
        out[dest]={'path':path,'source':source,'old':old,'new':new,
                   'data':data,'mode':mode,'blob':present}
    return out
def inspect():
    old=files()
    need(all(x['blob']==x['old'] for x in old.values()) or
         all(x['blob']==x['new'] for x in old.values()),
         'PARTIAL_SOURCE_STATE_REFUSED')
    new=all(x['blob']==x['new'] for x in old.values())
    state=live(expect_new=new)
    service=running()
    return {'status':'FINAL_ONLY_CODE_INSTALLED_DEFAULT_OFF' if new
            else 'READY_FOR_SUPERVISED_FINAL_ONLY_SOURCE_INSTALL',
            'files':len(SOURCES),'changes_made':False,
            'runtime':state['status'],'service_active':bool(service),
            'camera_motion_qualified':False,
            'print_authorized':False}
def downloads():
    payload={}
    for source,dest,old,new in SOURCES:
        with urlopen('https://raw.githubusercontent.com/'+REPO+'/'+REV+
                     '/'+source,timeout=20) as r:
            buf=r.read(MAX+1)
        need(0<len(buf)<=MAX and blob(buf)==new,
             'CANDIDATE_SOURCE_HASH_REFUSED')
        payload[dest]=buf
    return payload
def receipt(box,doc):
    atomic(box/'receipt.json',
           json.dumps(doc,sort_keys=True,indent=2).encode('ascii'),0o600)
def make_box():
    safedir(BACKUPS)
    path=BACKUPS/(PREFIX+datetime.now(timezone.utc).strftime(
        '%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(6))
    path.mkdir(mode=0o700)
    os.chmod(path,0o700)
    parent_sync(path)
    return path
def restore(box,doc):
    originals={}
    for i,(source,dest,old,new) in enumerate(SOURCES):
        entry=doc['files'][dest]
        original_blob=entry['old_blob']
        if old is None:
            need(original_blob is None,'CORRUPT_MISSING_SOURCE_RECORD')
            original=None
        else:
            original,_=read(box/('original_%d.py'%i))
            need(blob(original)==original_blob==old and
                 sha(original)==entry['sha256'],
                 'PRIVATE_BACKUP_CORRUPTED')
        path=BASE/'klipper'/dest
        if path.exists() or path.is_symlink():
            current,mode=read(path)
            need(blob(current) in (original_blob,new) and
                 mode==entry['mode'],
                 'OWNER_EDIT_OR_SOURCE_MODE_REFUSED')
        else:
            need(original_blob is None,'ORIGINAL_SOURCE_DISAPPEARED')
        originals[dest]=original
    for source,dest,old,new in SOURCES:
        path=BASE/'klipper'/dest
        data=originals[dest]
        if data is None:
            if path.exists():
                path.unlink()
                parent_sync(path)
        elif not path.exists() or blob(read(path)[0])!=old:
            atomic(path,data,doc['files'][dest]['mode'])
        need((not path.exists()) if old is None else
             blob(read(path)[0])==old,'ORIGINAL_RESTORE_FAILED')
    doc['phase']='ORIGINAL_SOURCES_RESTORED'
    receipt(box,doc)
def restart(before,expect_new):
    sudo=shutil.which('sudo');ctl=shutil.which('systemctl')
    need(bool(sudo and ctl),'SYSTEMD_OR_SUDO_UNAVAILABLE')
    p=subprocess.run([sudo,ctl,'restart','klipper'],
           stdin=None,stdout=None,stderr=None,check=False,timeout=120)
    need(p.returncode==0,'KLIPPER_RESTART_NONZERO')
    deadline=time.monotonic()+95
    previous=None
    while time.monotonic()<deadline:
        try:
            now=running()
            if generation_changed(before,now):
                if (previous is not None and
                    previous.get('InvocationID')==now.get('InvocationID') and
                    previous.get('MainPID')==now.get('MainPID')):
                    break
                previous=now
        except (OSError,Refuse):
            previous=None
        time.sleep(1)
    else:raise Refuse('NEW_SERVICE_GENERATION_NOT_VERIFIED')
    while time.monotonic()<deadline:
        try:return live(expect_new=expect_new)
        except (OSError,Refuse,KeyError,ValueError):
            time.sleep(1)
    raise Refuse('NEW_LOADED_KLIPPER_RUNTIME_NOT_VERIFIED')
def install():
    global LAST_RECEIPT
    need(inspect()['status']=='READY_FOR_SUPERVISED_FINAL_ONLY_SOURCE_INSTALL',
         'NOT_READY_OR_ALREADY_INSTALLED')
    sudo_auth()
    payload=downloads()
    old=files()
    need(all(x['blob']==x['old'] for x in old.values()),
         'SOURCE_CHANGED_BEFORE_BACKUP')
    live(expect_new=False)
    before=running()
    box=make_box()
    LAST_RECEIPT=str(box/'receipt.json')
    doc={'schema':SCHEMA,'candidate_revision':REV,
         'phase':'BACKUP_IN_PROGRESS','files':{}}
    for i,(source,dest,oldblob,newblob) in enumerate(SOURCES):
        entry=old[dest]
        doc['files'][dest]={
            'old_blob':entry['blob'],
            'new_blob':newblob,
            'sha256':sha(entry['data']) if entry['data'] is not None else None,
            'mode':entry['mode']}
        if entry['data'] is not None:
            atomic(box/('original_%d.py'%i),entry['data'],0o600)
    doc['phase']='BACKUP_COMPLETE';receipt(box,doc)
    try:
        live(expect_new=False)
        need(all(files()[d]['blob']==old[d]['blob'] for d in old),
             'SOURCE_CHANGED_DURING_PRIVATE_BACKUP')
        for source,dest,oldblob,newblob in SOURCES:
            entry=old[dest]
            atomic(BASE/'klipper'/dest,payload[dest],entry['mode'])
            need(blob(read(BASE/'klipper'/dest)[0])==newblob,
                 'CANDIDATE_SOURCE_INSTALL_HASH_MISMATCH')
        doc['phase']='NEW_SOURCES_WRITTEN';receipt(box,doc)
        restart(before,expect_new=True)
        doc['phase']='NEW_RUNTIME_VERIFIED';receipt(box,doc)
        return {'status':'NEW_RUNTIME_VERIFIED',
                'native_vaoc_active_print_qualified':False,
                'camera_motion_authorized':False,
                'physical_printer_tested':False,
                'receipt':str(box/'receipt.json')}
    except Exception as exc:
        doc['phase']='INSTALL_FAILED'
        doc['exception_type']=type(exc).__name__;receipt(box,doc)
        try:
            restore(box,doc)
            try:recovery_base=running()
            except Refuse:recovery_base=before
            restart(recovery_base,expect_new=False)
            doc['phase']='ORIGINAL_RUNTIME_VERIFIED';receipt(box,doc)
        except Exception:
            raise Refuse('INSTALL_REFUSED_RECOVERY_REQUIRES_PRIVATE_RECEIPT_REVIEW')
        raise Refuse('INSTALL_REFUSED_ORIGINAL_RUNTIME_RESTORED')
def rollback(path):
    box=Path(path).resolve().parent
    need(box.parent==BACKUPS and box.name.startswith(PREFIX) and
         not box.is_symlink(),'UNREVIEWED_RECEIPT_DIRECTORY')
    doc=json.loads(read(box/'receipt.json')[0])
    need(doc.get('schema')==SCHEMA and doc.get('candidate_revision')==REV
         and doc.get('phase') in ('NEW_RUNTIME_VERIFIED',
          'INSTALL_FAILED','BACKUP_COMPLETE','NEW_SOURCES_WRITTEN',
          'ORIGINAL_SOURCES_RESTORED'),
         'PRIVATE_RECEIPT_NOT_REVIEWED')
    # Never recover across a known active print.
    live(expect_new=True)
    sudo_auth()
    before=running()
    restore(box,doc)
    restart(before,expect_new=False)
    doc['phase']='ORIGINAL_RUNTIME_VERIFIED';receipt(box,doc)
    return {'status':'ORIGINAL_RUNTIME_VERIFIED',
            'files_restored':len(SOURCES)}
def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action',choices=('check','status','install','rollback'))
    ap.add_argument('--ack-idle-maintenance-window',action='store_true')
    ap.add_argument('--receipt')
    args=ap.parse_args()
    try:
        if args.action in ('check','status'):
            result=inspect()
        else:
            need(args.ack_idle_maintenance_window,
                 'OWNER_NO_NEW_PRINTS_ACK_REQUIRED')
            result=install() if args.action=='install' else rollback(
                args.receipt or '')
        print(json.dumps(result,sort_keys=True,indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({'status':'REFUSED',
          'reason_code':str(exc)[:125] if isinstance(exc,Refuse)
                        else type(exc).__name__,
          'private_receipt':LAST_RECEIPT,
          'camera_motion_authorized':False,
          'printer_print_authorized':False},indent=2))
        return 2
if __name__=='__main__':
    raise SystemExit(main())
,end).start()<
             re.search(r'(?m)^\s*M84\s*
         'NATIVE_END_PRINT_PHASE_ORDER_NOT_REVIEWED')
    hand=status['auto_xy_ratos_handoff_rc16']
    need(all(hand.get(k) is True for k in (
           'enabled','armed','sd_api_guarded','resume_api_guarded'))
         and hand.get('busy') is False,
         'ORIGINAL_PROTECTED_HANDOFF_NOT_IDLE')
    pp=moon('/printer/objects/query?auto_xy_postprint_rc16'
            )['status']['auto_xy_postprint_rc16']
    need(pp.get('enabled') is True and
         pp.get('hook_installed') is True and
         pp.get('cancel_entry_guard_healthy') is True and
         pp.get('next_print_armed') is False and
         pp.get('active_postprint_session') is False and
         pp.get('owner_mechanical_clearance_ack') is False and
         pp.get('replaces_end_print') is False and
         pp.get('replaces_finish_gate') is False,
         'ORIGINAL_POSTPRINT_RUNTIME_NOT_IDLE_GUARDED')
    need(pp.get('terminal_position_proof')=='SIGNED_INLINE_ANCHOR_V2' and
         pp.get('printing_start_marker')=='AUTHENTICATED_PRINTING_BEGAN_V1',
         'EXACT_PR62_RUNTIME_NOT_ESTABLISHED')
    if expect_new:
        need(pp.get('postprint_measurement_type')=='ABSOLUTE_FINAL_XY_V1'
             and pp.get('original_end_hook_registered') is True
             and pp.get('native_vaoc_active_print_qualified') is False,
             'NEW_HOOK_RUNTIME_OR_DEFAULT_OFF_NOT_VERIFIED')
    need(status.get('print_stats',{}).get('state') in (
         'standby','complete','cancelled'),'PRINT_NOT_SAFELY_IDLE')
    need(status.get('virtual_sdcard',{}).get('is_active') is False,
         'ACTIVE_SD_FILE')
    need(status.get('gcode_macro _VAOC',{}).get('is_started') is False,
         'NATIVE_VAOC_ACTIVE')
    flags=status.get('save_variables',{}).get('variables',{})
    need(all(flags.get(k) in (None,False,0,'0') for k in (
         'auto_xy_v2_fault','auto_xy_v2_in_progress')),
         'AUTOXY_SAVED_FAULT_OR_PROGRESS')
    return {'status':'FINAL_ONLY_NATIVE_HOOK_IDLE_GUARDED'
                     if expect_new else 'ORIGINAL_PR62_IDLE_GUARDED'}
def files():
    safedir(BASE);safedir(BASE/'klipper');safedir(BASE/'workers')
    need(blob(read(BASE/'klipper/auto_xy_ratos_handoff_rc16.py')[0])
         in HANDOFF_BLOBS,'ORIGINAL_PROTECTED_HANDOFF_SOURCE_UNKNOWN')
    need(blob(read(BASE/'workers/rc16_postprint_terminal_lab.py')[0])
         ==WORKER_BLOB,'ORIGINAL_SIGNED_FILE_WORKER_CHANGED')
    out={}
    for source,dest,old,new in SOURCES:
        path=BASE/'klipper'/dest
        exists=path.exists() or path.is_symlink()
        if exists:
            data,mode=read(path)
            present=blob(data)
        else:
            data=None;mode=0o644;present=None
        need(present in (old,new),'UNKNOWN_OWNER_MODIFIED_POSTPRINT_SOURCE')
        out[dest]={'path':path,'source':source,'old':old,'new':new,
                   'data':data,'mode':mode,'blob':present}
    return out
def inspect():
    old=files()
    need(all(x['blob']==x['old'] for x in old.values()) or
         all(x['blob']==x['new'] for x in old.values()),
         'PARTIAL_SOURCE_STATE_REFUSED')
    new=all(x['blob']==x['new'] for x in old.values())
    state=live(expect_new=new)
    service=running()
    return {'status':'FINAL_ONLY_CODE_INSTALLED_DEFAULT_OFF' if new
            else 'READY_FOR_SUPERVISED_FINAL_ONLY_SOURCE_INSTALL',
            'files':len(SOURCES),'changes_made':False,
            'runtime':state['status'],'service_active':bool(service),
            'camera_motion_qualified':False,
            'print_authorized':False}
def downloads():
    payload={}
    for source,dest,old,new in SOURCES:
        with urlopen('https://raw.githubusercontent.com/'+REPO+'/'+REV+
                     '/'+source,timeout=20) as r:
            buf=r.read(MAX+1)
        need(0<len(buf)<=MAX and blob(buf)==new,
             'CANDIDATE_SOURCE_HASH_REFUSED')
        payload[dest]=buf
    return payload
def receipt(box,doc):
    atomic(box/'receipt.json',
           json.dumps(doc,sort_keys=True,indent=2).encode('ascii'),0o600)
def make_box():
    safedir(BACKUPS)
    path=BACKUPS/(PREFIX+datetime.now(timezone.utc).strftime(
        '%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(6))
    path.mkdir(mode=0o700)
    os.chmod(path,0o700)
    parent_sync(path)
    return path
def restore(box,doc):
    originals={}
    for i,(source,dest,old,new) in enumerate(SOURCES):
        entry=doc['files'][dest]
        original_blob=entry['old_blob']
        if old is None:
            need(original_blob is None,'CORRUPT_MISSING_SOURCE_RECORD')
            original=None
        else:
            original,_=read(box/('original_%d.py'%i))
            need(blob(original)==original_blob==old and
                 sha(original)==entry['sha256'],
                 'PRIVATE_BACKUP_CORRUPTED')
        path=BASE/'klipper'/dest
        if path.exists() or path.is_symlink():
            current,mode=read(path)
            need(blob(current) in (original_blob,new) and
                 mode==entry['mode'],
                 'OWNER_EDIT_OR_SOURCE_MODE_REFUSED')
        else:
            need(original_blob is None,'ORIGINAL_SOURCE_DISAPPEARED')
        originals[dest]=original
    for source,dest,old,new in SOURCES:
        path=BASE/'klipper'/dest
        data=originals[dest]
        if data is None:
            if path.exists():
                path.unlink()
                parent_sync(path)
        elif not path.exists() or blob(read(path)[0])!=old:
            atomic(path,data,doc['files'][dest]['mode'])
        need((not path.exists()) if old is None else
             blob(read(path)[0])==old,'ORIGINAL_RESTORE_FAILED')
    doc['phase']='ORIGINAL_SOURCES_RESTORED'
    receipt(box,doc)
def restart(before,expect_new):
    sudo=shutil.which('sudo');ctl=shutil.which('systemctl')
    need(bool(sudo and ctl),'SYSTEMD_OR_SUDO_UNAVAILABLE')
    p=subprocess.run([sudo,ctl,'restart','klipper'],
           stdin=None,stdout=None,stderr=None,check=False,timeout=120)
    need(p.returncode==0,'KLIPPER_RESTART_NONZERO')
    deadline=time.monotonic()+95
    previous=None
    while time.monotonic()<deadline:
        try:
            now=running()
            if generation_changed(before,now):
                if (previous is not None and
                    previous.get('InvocationID')==now.get('InvocationID') and
                    previous.get('MainPID')==now.get('MainPID')):
                    break
                previous=now
        except (OSError,Refuse):
            previous=None
        time.sleep(1)
    else:raise Refuse('NEW_SERVICE_GENERATION_NOT_VERIFIED')
    while time.monotonic()<deadline:
        try:return live(expect_new=expect_new)
        except (OSError,Refuse,KeyError,ValueError):
            time.sleep(1)
    raise Refuse('NEW_LOADED_KLIPPER_RUNTIME_NOT_VERIFIED')
def install():
    global LAST_RECEIPT
    need(inspect()['status']=='READY_FOR_SUPERVISED_FINAL_ONLY_SOURCE_INSTALL',
         'NOT_READY_OR_ALREADY_INSTALLED')
    sudo_auth()
    payload=downloads()
    old=files()
    need(all(x['blob']==x['old'] for x in old.values()),
         'SOURCE_CHANGED_BEFORE_BACKUP')
    live(expect_new=False)
    before=running()
    box=make_box()
    LAST_RECEIPT=str(box/'receipt.json')
    doc={'schema':SCHEMA,'candidate_revision':REV,
         'phase':'BACKUP_IN_PROGRESS','files':{}}
    for i,(source,dest,oldblob,newblob) in enumerate(SOURCES):
        entry=old[dest]
        doc['files'][dest]={
            'old_blob':entry['blob'],
            'new_blob':newblob,
            'sha256':sha(entry['data']) if entry['data'] is not None else None,
            'mode':entry['mode']}
        if entry['data'] is not None:
            atomic(box/('original_%d.py'%i),entry['data'],0o600)
    doc['phase']='BACKUP_COMPLETE';receipt(box,doc)
    try:
        live(expect_new=False)
        need(all(files()[d]['blob']==old[d]['blob'] for d in old),
             'SOURCE_CHANGED_DURING_PRIVATE_BACKUP')
        for source,dest,oldblob,newblob in SOURCES:
            entry=old[dest]
            atomic(BASE/'klipper'/dest,payload[dest],entry['mode'])
            need(blob(read(BASE/'klipper'/dest)[0])==newblob,
                 'CANDIDATE_SOURCE_INSTALL_HASH_MISMATCH')
        doc['phase']='NEW_SOURCES_WRITTEN';receipt(box,doc)
        restart(before,expect_new=True)
        doc['phase']='NEW_RUNTIME_VERIFIED';receipt(box,doc)
        return {'status':'NEW_RUNTIME_VERIFIED',
                'native_vaoc_active_print_qualified':False,
                'camera_motion_authorized':False,
                'physical_printer_tested':False,
                'receipt':str(box/'receipt.json')}
    except Exception as exc:
        doc['phase']='INSTALL_FAILED'
        doc['exception_type']=type(exc).__name__;receipt(box,doc)
        try:
            restore(box,doc)
            try:recovery_base=running()
            except Refuse:recovery_base=before
            restart(recovery_base,expect_new=False)
            doc['phase']='ORIGINAL_RUNTIME_VERIFIED';receipt(box,doc)
        except Exception:
            raise Refuse('INSTALL_REFUSED_RECOVERY_REQUIRES_PRIVATE_RECEIPT_REVIEW')
        raise Refuse('INSTALL_REFUSED_ORIGINAL_RUNTIME_RESTORED')
def rollback(path):
    box=Path(path).resolve().parent
    need(box.parent==BACKUPS and box.name.startswith(PREFIX) and
         not box.is_symlink(),'UNREVIEWED_RECEIPT_DIRECTORY')
    doc=json.loads(read(box/'receipt.json')[0])
    need(doc.get('schema')==SCHEMA and doc.get('candidate_revision')==REV
         and doc.get('phase') in ('NEW_RUNTIME_VERIFIED',
          'INSTALL_FAILED','BACKUP_COMPLETE','NEW_SOURCES_WRITTEN',
          'ORIGINAL_SOURCES_RESTORED'),
         'PRIVATE_RECEIPT_NOT_REVIEWED')
    # Never recover across a known active print.
    live(expect_new=True)
    sudo_auth()
    before=running()
    restore(box,doc)
    restart(before,expect_new=False)
    doc['phase']='ORIGINAL_RUNTIME_VERIFIED';receipt(box,doc)
    return {'status':'ORIGINAL_RUNTIME_VERIFIED',
            'files_restored':len(SOURCES)}
def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action',choices=('check','status','install','rollback'))
    ap.add_argument('--ack-idle-maintenance-window',action='store_true')
    ap.add_argument('--receipt')
    args=ap.parse_args()
    try:
        if args.action in ('check','status'):
            result=inspect()
        else:
            need(args.ack_idle_maintenance_window,
                 'OWNER_NO_NEW_PRINTS_ACK_REQUIRED')
            result=install() if args.action=='install' else rollback(
                args.receipt or '')
        print(json.dumps(result,sort_keys=True,indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({'status':'REFUSED',
          'reason_code':str(exc)[:125] if isinstance(exc,Refuse)
                        else type(exc).__name__,
          'private_receipt':LAST_RECEIPT,
          'camera_motion_authorized':False,
          'printer_print_authorized':False},indent=2))
        return 2
if __name__=='__main__':
    raise SystemExit(main())
,end).start(),
         'NATIVE_END_PRINT_PHASE_ORDER_NOT_REVIEWED')
    hand=status['auto_xy_ratos_handoff_rc16']
    need(all(hand.get(k) is True for k in (
           'enabled','armed','sd_api_guarded','resume_api_guarded'))
         and hand.get('busy') is False,
         'ORIGINAL_PROTECTED_HANDOFF_NOT_IDLE')
    pp=moon('/printer/objects/query?auto_xy_postprint_rc16'
            )['status']['auto_xy_postprint_rc16']
    need(pp.get('enabled') is True and
         pp.get('hook_installed') is True and
         pp.get('cancel_entry_guard_healthy') is True and
         pp.get('next_print_armed') is False and
         pp.get('active_postprint_session') is False and
         pp.get('owner_mechanical_clearance_ack') is False and
         pp.get('replaces_end_print') is False and
         pp.get('replaces_finish_gate') is False,
         'ORIGINAL_POSTPRINT_RUNTIME_NOT_IDLE_GUARDED')
    need(pp.get('terminal_position_proof')=='SIGNED_INLINE_ANCHOR_V2' and
         pp.get('printing_start_marker')=='AUTHENTICATED_PRINTING_BEGAN_V1',
         'EXACT_PR62_RUNTIME_NOT_ESTABLISHED')
    if expect_new:
        need(pp.get('postprint_measurement_type')=='ABSOLUTE_FINAL_XY_V1'
             and pp.get('original_end_hook_registered') is True
             and pp.get('native_vaoc_active_print_qualified') is False,
             'NEW_HOOK_RUNTIME_OR_DEFAULT_OFF_NOT_VERIFIED')
    need(status.get('print_stats',{}).get('state') in (
         'standby','complete','cancelled'),'PRINT_NOT_SAFELY_IDLE')
    need(status.get('virtual_sdcard',{}).get('is_active') is False,
         'ACTIVE_SD_FILE')
    need(status.get('gcode_macro _VAOC',{}).get('is_started') is False,
         'NATIVE_VAOC_ACTIVE')
    flags=status.get('save_variables',{}).get('variables',{})
    need(all(flags.get(k) in (None,False,0,'0') for k in (
         'auto_xy_v2_fault','auto_xy_v2_in_progress')),
         'AUTOXY_SAVED_FAULT_OR_PROGRESS')
    return {'status':'FINAL_ONLY_NATIVE_HOOK_IDLE_GUARDED'
                     if expect_new else 'ORIGINAL_PR62_IDLE_GUARDED'}
def files():
    safedir(BASE);safedir(BASE/'klipper');safedir(BASE/'workers')
    need(blob(read(BASE/'klipper/auto_xy_ratos_handoff_rc16.py')[0])
         in HANDOFF_BLOBS,'ORIGINAL_PROTECTED_HANDOFF_SOURCE_UNKNOWN')
    need(blob(read(BASE/'workers/rc16_postprint_terminal_lab.py')[0])
         ==WORKER_BLOB,'ORIGINAL_SIGNED_FILE_WORKER_CHANGED')
    out={}
    for source,dest,old,new in SOURCES:
        path=BASE/'klipper'/dest
        exists=path.exists() or path.is_symlink()
        if exists:
            data,mode=read(path)
            present=blob(data)
        else:
            data=None;mode=0o644;present=None
        need(present in (old,new),'UNKNOWN_OWNER_MODIFIED_POSTPRINT_SOURCE')
        out[dest]={'path':path,'source':source,'old':old,'new':new,
                   'data':data,'mode':mode,'blob':present}
    return out
def inspect():
    old=files()
    need(all(x['blob']==x['old'] for x in old.values()) or
         all(x['blob']==x['new'] for x in old.values()),
         'PARTIAL_SOURCE_STATE_REFUSED')
    new=all(x['blob']==x['new'] for x in old.values())
    state=live(expect_new=new)
    service=running()
    return {'status':'FINAL_ONLY_CODE_INSTALLED_DEFAULT_OFF' if new
            else 'READY_FOR_SUPERVISED_FINAL_ONLY_SOURCE_INSTALL',
            'files':len(SOURCES),'changes_made':False,
            'runtime':state['status'],'service_active':bool(service),
            'camera_motion_qualified':False,
            'print_authorized':False}
def downloads():
    payload={}
    for source,dest,old,new in SOURCES:
        with urlopen('https://raw.githubusercontent.com/'+REPO+'/'+REV+
                     '/'+source,timeout=20) as r:
            buf=r.read(MAX+1)
        need(0<len(buf)<=MAX and blob(buf)==new,
             'CANDIDATE_SOURCE_HASH_REFUSED')
        payload[dest]=buf
    return payload
def receipt(box,doc):
    atomic(box/'receipt.json',
           json.dumps(doc,sort_keys=True,indent=2).encode('ascii'),0o600)
def make_box():
    safedir(BACKUPS)
    path=BACKUPS/(PREFIX+datetime.now(timezone.utc).strftime(
        '%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(6))
    path.mkdir(mode=0o700)
    os.chmod(path,0o700)
    parent_sync(path)
    return path
def restore(box,doc):
    originals={}
    for i,(source,dest,old,new) in enumerate(SOURCES):
        entry=doc['files'][dest]
        original_blob=entry['old_blob']
        if old is None:
            need(original_blob is None,'CORRUPT_MISSING_SOURCE_RECORD')
            original=None
        else:
            original,_=read(box/('original_%d.py'%i))
            need(blob(original)==original_blob==old and
                 sha(original)==entry['sha256'],
                 'PRIVATE_BACKUP_CORRUPTED')
        path=BASE/'klipper'/dest
        if path.exists() or path.is_symlink():
            current,mode=read(path)
            need(blob(current) in (original_blob,new) and
                 mode==entry['mode'],
                 'OWNER_EDIT_OR_SOURCE_MODE_REFUSED')
        else:
            need(original_blob is None,'ORIGINAL_SOURCE_DISAPPEARED')
        originals[dest]=original
    for source,dest,old,new in SOURCES:
        path=BASE/'klipper'/dest
        data=originals[dest]
        if data is None:
            if path.exists():
                path.unlink()
                parent_sync(path)
        elif not path.exists() or blob(read(path)[0])!=old:
            atomic(path,data,doc['files'][dest]['mode'])
        need((not path.exists()) if old is None else
             blob(read(path)[0])==old,'ORIGINAL_RESTORE_FAILED')
    doc['phase']='ORIGINAL_SOURCES_RESTORED'
    receipt(box,doc)
def restart(before,expect_new):
    sudo=shutil.which('sudo');ctl=shutil.which('systemctl')
    need(bool(sudo and ctl),'SYSTEMD_OR_SUDO_UNAVAILABLE')
    p=subprocess.run([sudo,ctl,'restart','klipper'],
           stdin=None,stdout=None,stderr=None,check=False,timeout=120)
    need(p.returncode==0,'KLIPPER_RESTART_NONZERO')
    deadline=time.monotonic()+95
    previous=None
    while time.monotonic()<deadline:
        try:
            now=running()
            if generation_changed(before,now):
                if (previous is not None and
                    previous.get('InvocationID')==now.get('InvocationID') and
                    previous.get('MainPID')==now.get('MainPID')):
                    break
                previous=now
        except (OSError,Refuse):
            previous=None
        time.sleep(1)
    else:raise Refuse('NEW_SERVICE_GENERATION_NOT_VERIFIED')
    while time.monotonic()<deadline:
        try:return live(expect_new=expect_new)
        except (OSError,Refuse,KeyError,ValueError):
            time.sleep(1)
    raise Refuse('NEW_LOADED_KLIPPER_RUNTIME_NOT_VERIFIED')
def install():
    global LAST_RECEIPT
    need(inspect()['status']=='READY_FOR_SUPERVISED_FINAL_ONLY_SOURCE_INSTALL',
         'NOT_READY_OR_ALREADY_INSTALLED')
    sudo_auth()
    payload=downloads()
    old=files()
    need(all(x['blob']==x['old'] for x in old.values()),
         'SOURCE_CHANGED_BEFORE_BACKUP')
    live(expect_new=False)
    before=running()
    box=make_box()
    LAST_RECEIPT=str(box/'receipt.json')
    doc={'schema':SCHEMA,'candidate_revision':REV,
         'phase':'BACKUP_IN_PROGRESS','files':{}}
    for i,(source,dest,oldblob,newblob) in enumerate(SOURCES):
        entry=old[dest]
        doc['files'][dest]={
            'old_blob':entry['blob'],
            'new_blob':newblob,
            'sha256':sha(entry['data']) if entry['data'] is not None else None,
            'mode':entry['mode']}
        if entry['data'] is not None:
            atomic(box/('original_%d.py'%i),entry['data'],0o600)
    doc['phase']='BACKUP_COMPLETE';receipt(box,doc)
    try:
        live(expect_new=False)
        need(all(files()[d]['blob']==old[d]['blob'] for d in old),
             'SOURCE_CHANGED_DURING_PRIVATE_BACKUP')
        for source,dest,oldblob,newblob in SOURCES:
            entry=old[dest]
            atomic(BASE/'klipper'/dest,payload[dest],entry['mode'])
            need(blob(read(BASE/'klipper'/dest)[0])==newblob,
                 'CANDIDATE_SOURCE_INSTALL_HASH_MISMATCH')
        doc['phase']='NEW_SOURCES_WRITTEN';receipt(box,doc)
        restart(before,expect_new=True)
        doc['phase']='NEW_RUNTIME_VERIFIED';receipt(box,doc)
        return {'status':'NEW_RUNTIME_VERIFIED',
                'native_vaoc_active_print_qualified':False,
                'camera_motion_authorized':False,
                'physical_printer_tested':False,
                'receipt':str(box/'receipt.json')}
    except Exception as exc:
        doc['phase']='INSTALL_FAILED'
        doc['exception_type']=type(exc).__name__;receipt(box,doc)
        try:
            restore(box,doc)
            try:recovery_base=running()
            except Refuse:recovery_base=before
            restart(recovery_base,expect_new=False)
            doc['phase']='ORIGINAL_RUNTIME_VERIFIED';receipt(box,doc)
        except Exception:
            raise Refuse('INSTALL_REFUSED_RECOVERY_REQUIRES_PRIVATE_RECEIPT_REVIEW')
        raise Refuse('INSTALL_REFUSED_ORIGINAL_RUNTIME_RESTORED')
def rollback(path):
    box=Path(path).resolve().parent
    need(box.parent==BACKUPS and box.name.startswith(PREFIX) and
         not box.is_symlink(),'UNREVIEWED_RECEIPT_DIRECTORY')
    doc=json.loads(read(box/'receipt.json')[0])
    need(doc.get('schema')==SCHEMA and doc.get('candidate_revision')==REV
         and doc.get('phase') in ('NEW_RUNTIME_VERIFIED',
          'INSTALL_FAILED','BACKUP_COMPLETE','NEW_SOURCES_WRITTEN',
          'ORIGINAL_SOURCES_RESTORED'),
         'PRIVATE_RECEIPT_NOT_REVIEWED')
    # Never recover across a known active print.
    live(expect_new=True)
    sudo_auth()
    before=running()
    restore(box,doc)
    restart(before,expect_new=False)
    doc['phase']='ORIGINAL_RUNTIME_VERIFIED';receipt(box,doc)
    return {'status':'ORIGINAL_RUNTIME_VERIFIED',
            'files_restored':len(SOURCES)}
def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action',choices=('check','status','install','rollback'))
    ap.add_argument('--ack-idle-maintenance-window',action='store_true')
    ap.add_argument('--receipt')
    args=ap.parse_args()
    try:
        if args.action in ('check','status'):
            result=inspect()
        else:
            need(args.ack_idle_maintenance_window,
                 'OWNER_NO_NEW_PRINTS_ACK_REQUIRED')
            result=install() if args.action=='install' else rollback(
                args.receipt or '')
        print(json.dumps(result,sort_keys=True,indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({'status':'REFUSED',
          'reason_code':str(exc)[:125] if isinstance(exc,Refuse)
                        else type(exc).__name__,
          'private_receipt':LAST_RECEIPT,
          'camera_motion_authorized':False,
          'printer_print_authorized':False},indent=2))
        return 2
if __name__=='__main__':
    raise SystemExit(main())
