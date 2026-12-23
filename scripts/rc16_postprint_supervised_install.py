#!/usr/bin/env python3
"""RC16 supervised post-print transactional installer/rollback.

The operator opts into collision-safe post-print trial *one print at a time*.
This installs a disabled-by-default Klipper extension and Mainsail macros.
No calibration occurs at installation. No owner G-code, camera/commissioning
data, save_variables or stored nozzle offsets are modified.

Only the exact owner-confirmed 22 December 2026 installed RC16 source set
may be upgraded. Unknown local edits/links/permissions fail BEFORE writing.
Sources come from an immutable GitHub commit, each Git blob hash verified.

Usage: python3 -B ... check
       python3 -B ... install --ack-supervised
       python3 -B ... status
       python3 -B ... rollback --receipt PATH
       python3 -B ... rollback --receipt PATH --offline-rollback
"""
import argparse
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
from urllib.parse import quote
from urllib.request import urlopen

SOURCE_REV='33b4c4c14f64530f25dbfaedc87514f6791a4c3b'
REPO='peteoak/ratos-vaoc-auto-xy'
ROOT=Path('/home/pi/auto_xy')
CONFIG=Path('/home/pi/printer_data/config')
EXTRAS=Path('/home/pi/klipper/klippy/extras')
BACKUP=Path('/home/pi/AutoXY_Postprint_RC16_Backups')
MAX_REMOTE_BYTES=3*1024*1024
MAX_CONFIG_BYTES=3*1024*1024
MAX_SOURCE_BYTES=3*1024*1024
INCLUDE=b'\n[include auto_xy_postprint_rc16.cfg]\n'

# User-supplied source fingerprints, independently reconciled with canonical
# GitHub contents, NOT just matching file lengths.
ORIGINALS={
    'klipper/auto_xy_gate.py':
        '6d792c1c350cfe90d9f1bc9f9ed04ac2d0488a690b604956897019f86c22b7d2',
    'klipper/auto_xy_ratos_handoff_rc16.py':
        '780eb319a5b8c7bc21df4732d745c7d93f91ba8d799356cc26f1c007793caa07',
    'workers/rc16_prepare_worker.py':
        '6dc982298f97dad7c2001afd8e62ff766789963d67ef2f4c5929a06ce5430341',
    'vision/auto_xy_vision_worker.py':
        'b7170ac13b941cb2a13785df8bf935fc2ba6a48d6c1d61b00d42cffce89ed925',
    'vision/auto_xy_detector_rc16.py':
        '533523b8fe57b5d7d875af18c342cdf976b1e561166f4be71c241ce90db19ff3',
}
# Mapping of immutable repository sources to ON-PRINTER destination file.
# These are Git blob SHA1 IDs (blob-size-prefix verified), not package signatures.
PAYLOADS={
    'src/auto_xy_ratos_handoff_rc16_postprint.py':(
        'klipper/auto_xy_ratos_handoff_rc16.py',
        'd073b459a14388629894437516516c408052b640'),
    'src/tools/rc16_prepare_worker_postprint.py':(
        'workers/rc16_prepare_worker.py',
        'f6aaa1d0ac57fe0c9f6cbea9c32612d822fc73bb'),
    'src/tools/rc16_postprint_terminal_lab.py':(
        'workers/rc16_postprint_terminal_lab.py',
        '1f0b36319d5dea4695f4b1789f481b1363bee6a8'),
    'src/auto_xy_postprint_rc16.py':(
        'klipper/auto_xy_postprint_rc16.py',
        '010015b7144b91e7a804fc471b0e5aaa51f24a82'),
    'src/auto_xy_postprint_rc16_supervised.py':(
        'klipper/auto_xy_postprint_rc16_supervised.py',
        'd4cc9eba28c8102618726eeeaf4ebef23c980bdc'),
    'src/auto_xy_postprint_end_origin_rc16_lab.py':(
        'klipper/auto_xy_postprint_end_origin_rc16_lab.py',
        '6406f9591d85ece5a35d0c2ba69ae74535e97084'),
    'src/auto_xy_postprint_cancel_interceptor_rc16_lab.py':(
        'klipper/auto_xy_postprint_cancel_interceptor_rc16_lab.py',
        'cc2d778baa15a820e03063d80d80b7f628d83216'),
    'src/auto_xy_postprint_measure_rc16_lab.py':(
        'klipper/auto_xy_postprint_measure_rc16_lab.py',
        'dca6cceda8edd9738af53bb4c668c416d4eb2bca'),
    'src/auto_xy_postprint_supervised_rc16_lab.py':(
        'klipper/auto_xy_postprint_supervised_rc16_lab.py',
        'bb01891fe78e4784225455b5874d597926d5737f'),
    'config/auto_xy_postprint_rc16.cfg':(
        'config/auto_xy_postprint_rc16.cfg',
        'c3ec4681025933e4696c77db4e0d097538142916'),
}


class Refuse(RuntimeError):
    pass


def require(ok,message):
    if not ok:raise Refuse(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def git_blob(data):
    return hashlib.sha1(b'blob '+str(len(data)).encode('ascii')+
                        b'\0'+data).hexdigest()


def plain_regular(path,max_bytes=MAX_SOURCE_BYTES):
    """Reject symlinked paths, hardlinks, devices and oversized data."""
    for comp in (path,*list(path.parents)[:-1]):
        if comp.is_symlink():
            raise Refuse('Source path contains a symlink: '+str(path))
    info=path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink==1
            and 0<=info.st_size<=max_bytes,
            'Not a trusted regular source: '+str(path))
    with path.open('rb') as f:
        before=os.fstat(f.fileno())
        data=f.read(max_bytes+1)
        after=os.fstat(f.fileno())
    require(len(data)<=max_bytes
            and (before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns)
            ==(after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns),
            'Source changed while reading: '+str(path))
    return data


def regular_directory(path):
    require(path.exists() and path.is_dir() and not path.is_symlink(),
            'Required directory missing or linked: '+str(path))


def target(root,path):
    """Payload paths anchored in the two reviewed roots."""
    if path.startswith('config/'):
        return root['config']/path.split('/',1)[1]
    return root['auto_xy']/path


def roots():
    return {'auto_xy':ROOT,'config':CONFIG,'extras':EXTRAS,
            'backups':BACKUP}


def local_preflight(r, *, fresh_install=True):
    regular_directory(r['auto_xy'])
    regular_directory(r['auto_xy']/'klipper')
    regular_directory(r['auto_xy']/'workers')
    regular_directory(r['auto_xy']/'vision')
    regular_directory(r['config'])
    regular_directory(r['extras'])
    if r['backups'].exists():
        regular_directory(r['backups'])
    for source,expected in ORIGINALS.items():
        path=target(r,source)
        actual=sha(plain_regular(path))
        require(actual==expected,
            'Installed AutoXY source differs from checked owner version: '+source)
    cfg=plain_regular(r['config']/'printer.cfg',MAX_CONFIG_BYTES)
    require(b'[include auto_xy_postprint_rc16.cfg]' not in cfg,
            'Already included postprint beta or a conflicting include')
    if fresh_install:
        for _,(dst,_) in PAYLOADS.items():
            path=target(r,dst)
            if dst in ORIGINALS:
                continue
            require(not path.exists() and not path.is_symlink(),
                    'Unrecognised existing postprint file: '+dst)
        link=r['extras']/'auto_xy_postprint_rc16.py'
        require(not link.exists() and not link.is_symlink(),
                'Unrecognised existing Klipper postprint addon link')
    return cfg


def _get(url):
    with urlopen(url,timeout=9) as reply:
        data=reply.read(MAX_REMOTE_BYTES+1)
    require(len(data)<=MAX_REMOTE_BYTES,'Oversized remote source refused')
    return data


def download_sources():
    require(len(SOURCE_REV)==40 and
            all(c in '0123456789abcdef' for c in SOURCE_REV),
            'No immutable merged GitHub commit pinned for postprint beta')
    staged={}
    for path,(dest,expected_blob) in PAYLOADS.items():
        raw=_get('https://raw.githubusercontent.com/'+REPO+'/'+SOURCE_REV+'/'+path)
        require(git_blob(raw)==expected_blob,
                'Pinned repository source digest mismatch: '+path)
        staged[dest]=raw
    return staged


def _moonraker_query(objects):
    qs='&'.join(quote(obj,safe='') for obj in objects)
    raw=_get('http://127.0.0.1:7125/printer/objects/query?'+qs)
    data=json.loads(raw)
    require(data.get('error') is None,'Moonraker rejected read-only status')
    result=data.get('result',{})
    require(isinstance(result,dict) and isinstance(result.get('status'),dict),
            'Moonraker active status incomplete')
    return result['status']


def assert_idle_printer(allow_unavailable=False):
    try:
        items=_moonraker_query([
            'print_stats','virtual_sdcard','gcode_macro _VAOC',
            'auto_xy_ratos_handoff_rc16','save_variables'])
        ps=items.get('print_stats',{})
        vs=items.get('virtual_sdcard',{})
        vaoc=items.get('gcode_macro _VAOC',{})
        handoff=items.get('auto_xy_ratos_handoff_rc16',{})
        variables=items.get('save_variables',{}).get('variables',{})
        require(ps.get('state') in ('standby','complete','cancelled','error')
                and vs.get('is_active') is False,
                'Printer not idle or virtual SD still active')
        require(vaoc.get('is_started') is False,
                'Native VAOC remains active; do not modify printer sources')
        require(handoff.get('enabled') is True and handoff.get('armed') is True
                and handoff.get('sd_api_guarded') is True
                and handoff.get('resume_api_guarded') is True,
                'Original RC16 protected handoff not fully armed')
        require(not variables.get('auto_xy_v2_fault',0)
                and not variables.get('auto_xy_v2_in_progress',0),
                'AutoXY safety markers unresolved; no upgrade')
        return True
    except (Refuse,OSError,ValueError,KeyError) as exc:
        if allow_unavailable:
            return False
        raise Refuse('Cannot prove printer idle/guarded: '+str(exc))


def _replace_regular(path,data):
    # Write a never-before-used sibling and atomic rename; preserve original
    # service path while the printer is offline and Klipper is restarting.
    require(path.parent.is_dir() and not path.parent.is_symlink(),
            'Invalid installation destination parent')
    temp=path.with_name('.'+path.name+'.autoxy-'+secrets.token_hex(8))
    try:
        fd=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|
                   getattr(os,'O_NOFOLLOW',0),0o644)
        with os.fdopen(fd,'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp,path)
    finally:
        if temp.exists():temp.unlink()


def _backup_for_install(r,payload):
    root=r['backups']
    if not root.exists():
        root.mkdir(mode=0o700)
    regular_directory(root)
    stamp=time.strftime('%Y%m%dT%H%M%S')+'-'+secrets.token_hex(6)
    directory=root/stamp
    directory.mkdir(mode=0o700)
    files=[]
    for n,(rel,data) in enumerate(payload.items()):
        dest=target(r,rel)
        exists=dest.exists()
        source=plain_regular(dest,MAX_CONFIG_BYTES) if exists else None
        if exists:
            name='original_%02d'%n
            _replace_regular(directory/name,source)
        else:
            name=None
        files.append({
            'dest':str(dest),'source_alias':rel,
            'existed':exists,'backup_name':name,
            'before_sha256':sha(source) if source is not None else None,
            'after_sha256':sha(data)})
    # The Klipper extras symlink is created only if absent.
    files.append({
        'dest':str(r['extras']/'auto_xy_postprint_rc16.py'),
        'kind':'symlink','existed':False,
        'link_target':str(r['auto_xy']/'klipper'/'auto_xy_postprint_rc16.py')})
    receipt={'format':'rc16-supervised-postprint-v1',
             'source_rev':SOURCE_REV,'created_at':stamp,
             'installed':False,'files':files}
    _replace_regular(directory/'receipt.json',
                     json.dumps(receipt,indent=2).encode('utf-8'))
    return directory,receipt


def _apply(r,files):
    for info in files:
        dest=Path(info['dest'])
        if info.get('kind')=='symlink':
            require(not dest.exists() and not dest.is_symlink(),
                    'Refusing to overwrite existing Klipper extras addon')
            dest.symlink_to(info['link_target'])
        else:
            payload=info['new_content']
            _replace_regular(dest,payload)
            require(sha(plain_regular(dest,MAX_CONFIG_BYTES))==
                    info['after_sha256'],
                    'Installed postprint source readback mismatch')


def _restore(r,directory,receipt,allow_unexpected=False):
    # Restore in reverse order and only after exact installed-file comparison.
    for info in reversed(receipt['files']):
        dest=Path(info['dest'])
        if info.get('kind')=='symlink':
            if dest.is_symlink():
                require(os.readlink(dest)==info['link_target'],
                        'Unrecognised external modification to postprint extra')
                dest.unlink()
            elif dest.exists():
                raise Refuse('Addon path replaced by unrelated file')
            continue
        if not dest.exists():
            require(not info['existed'],
                    'Modified original file disappeared during rollback: '+str(dest))
            continue
        actual=sha(plain_regular(dest,MAX_CONFIG_BYTES))
        require(actual in (info['after_sha256'],info['before_sha256']),
                'Postprint rollback REFUSED: destination changed since backup: '+str(dest))
        if info['existed']:
            restore=plain_regular(directory/info['backup_name'],MAX_CONFIG_BYTES)
            require(sha(restore)==info['before_sha256'],
                    'Protected original backup changed; stop')
            _replace_regular(dest,restore)
        else:
            dest.unlink()


def _restart_klipper():
    proc=subprocess.run(
        ['sudo','-n','systemctl','restart','klipper'],
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
        timeout=45,check=False)
    require(proc.returncode==0,'Klipper service restart failed; applying rollback')


def _verified_ready(max_seconds=60.):
    expiry=time.monotonic()+max_seconds
    last='not loaded'
    while time.monotonic()<expiry:
        try:
            items=_moonraker_query([
                'auto_xy_postprint_rc16','auto_xy_ratos_handoff_rc16'])
            post=items.get('auto_xy_postprint_rc16',{})
            handoff=items.get('auto_xy_ratos_handoff_rc16',{})
            if (post.get('enabled') is True
                    and post.get('hook_installed') is True
                    and post.get('cancel_entry_guard_healthy') is True
                    and post.get('next_print_armed') is False
                    and handoff.get('armed') is True
                    and handoff.get('sd_api_guarded') is True
                    and handoff.get('resume_api_guarded') is True):
                return True
            last='Klipper did not show required postprint/cancel/SD armed state'
        except (OSError,Refuse,ValueError,KeyError) as exc:
            last=type(exc).__name__
        time.sleep(.75)
    raise Refuse('Postprint addon never reported complete armed readiness: '+last)


def _mark_receipt(directory,receipt,installed):
    data=dict(receipt)
    data['installed']=bool(installed)
    _replace_regular(directory/'receipt.json',
                     json.dumps(data,indent=2).encode('utf-8'))


def install(r, *, ack, sources=None, restart=True):
    require(ack is True,'Operator must explicitly acknowledge supervised beta installation')
    assert_idle_printer()
    cfg=local_preflight(r)
    sources=download_sources() if sources is None else sources
    require(set(sources)=={target for target,blob in PAYLOADS.values()},
            'Installer payload destination list mismatch')
    for source,(dest,blobsha) in PAYLOADS.items():
        require(git_blob(sources[dest])==blobsha,
                'Generated payload digest failed before write: '+source)
    payload=dict(sources)
    payload['config/printer.cfg']=cfg+INCLUDE
    directory,receipt=_backup_for_install(r,payload)
    entries=[]
    for info in receipt['files']:
        item=dict(info)
        if item.get('kind')!='symlink':
            item['new_content']=payload[item['source_alias']]
        entries.append(item)
    try:
        _apply(r,entries)
        if restart:
            _restart_klipper()
            _verified_ready()
        _mark_receipt(directory,receipt,True)
        return {'status':'INSTALLED_SUPERVISED_BETA_DEFAULT_OFF',
                'receipt':str(directory/'receipt.json'),
                'source_rev':SOURCE_REV,
                'printer_verified_live':bool(restart)}
    except BaseException as exc:
        try:
            _restore(r,directory,receipt)
            if restart:
                _restart_klipper()
            _mark_receipt(directory,receipt,False)
        except BaseException as rollback:
            raise Refuse('INSTALL FAILED and automatic rollback needs manual review. '
                         'Receipt at '+str(directory)+
                         '; error types '+type(exc).__name__+' / '+
                         type(rollback).__name__)
        raise Refuse('Installation refused; original files restored and Klipper '
                     'restart attempted: '+type(exc).__name__+': '+str(exc))


def rollback(r,receipt_path,*,offline=False,restart=True):
    path=Path(receipt_path)
    require(path.name=='receipt.json' and
            path.parent.parent.resolve()==r['backups'].resolve()
            and not path.is_symlink(),
            'Invalid rollback receipt path')
    record=json.loads(plain_regular(path,MAX_CONFIG_BYTES))
    require(record.get('format')=='rc16-supervised-postprint-v1',
            'Unknown postprint installer receipt format')
    if not offline:
        assert_idle_printer()
    _restore(r,path.parent,record)
    if restart:
        _restart_klipper()
    _mark_receipt(path.parent,record,False)
    return {'status':'ROLLED_BACK_TO_EXACT_PRIOR_SOURCES',
            'receipt':str(path),
            'printer_restarted':bool(restart)}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('check','install','status','rollback'))
    parser.add_argument('--ack-supervised',action='store_true')
    parser.add_argument('--receipt')
    parser.add_argument('--offline-rollback',action='store_true')
    args=parser.parse_args(argv)
    try:
        r=roots()
        # PR40's historical installer failed on the actual RatOS Pi. Its
        # on-printer postprint runtime was never verified. Keep rollback and
        # status inspection accessible but DISALLOW further installs from
        # this superseded executable. The offline tests inject a fake Pi and
        # exercise install() separately, without ever invoking this CLI.
        if args.action in ('check','install'):
            raise Refuse(
                'PR40 POSTPRINT INSTALLER SUSPENDED after real Pi failure. '
                'Use the supported original AutoXY; only a future separately '
                'validated, versioned installer may enable postprint.')
        if args.action=='check':
            assert_idle_printer()
            cfg=local_preflight(r)
            result={'status':'READY_FOR_SOURCE_PINNED_POSTPRINT_BETA_INSTALL',
                    'source_rev':SOURCE_REV,
                    'matching_existing_sources':len(ORIGINALS),
                    'planned_payload_files':len(PAYLOADS),
                    'printer_cfg_append_only':True,
                    'backup_before_writes':True,
                    'no_camera_or_movement':True}
        elif args.action=='install':
            result=install(r,ack=args.ack_supervised)
        elif args.action=='rollback':
            require(args.receipt,'Rollback requires explicit installer receipt')
            result=rollback(r,args.receipt,offline=args.offline_rollback)
        else:
            items=_moonraker_query([
                'auto_xy_postprint_rc16','auto_xy_ratos_handoff_rc16'])
            addon=items.get('auto_xy_postprint_rc16',{})
            guard=items.get('auto_xy_ratos_handoff_rc16',{})
            result={'status':'ACTIVE' if (
                addon.get('enabled') and addon.get('hook_installed') and
                addon.get('cancel_entry_guard_healthy') and
                guard.get('armed') and guard.get('sd_api_guarded') and
                guard.get('resume_api_guarded')) else 'NOT_READY',
                'postprint':addon,'guarded_handoff':guard}
        print(json.dumps(result,sort_keys=True,indent=2))
        return 0
    except (Refuse,OSError,ValueError,KeyError,subprocess.TimeoutExpired) as exc:
        print(json.dumps({'status':'REFUSED','type':type(exc).__name__,
                          'reason':str(exc)[:350]},sort_keys=True),
              file=sys.stderr)
        return 2


if __name__=='__main__':
    sys.exit(main())
