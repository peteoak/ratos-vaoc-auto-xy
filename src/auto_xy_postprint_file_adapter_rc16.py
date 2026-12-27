"""RC16 source-only postprint file transaction adapter. Python 3.9.

No network, sudo, service, Klipper, G-code, camera, motor or offset actions.
Not connected to a live CLI. Restricted exact source allowlist, private
source backups, hash-checked atomic writes and rollback, and durable receipts.
Actual printer idle, pin download and restart checks belong to a separately
reviewed release adapter; this module does not authorize any installation.
"""
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat
import time

MAX=3*1024*1024
INCLUDE=b'\n[include auto_xy_postprint_rc16.cfg]\n'
ORIGINALS={
 'klipper/auto_xy_gate.py':'6d792c1c350cfe90d9f1bc9f9ed04ac2d0488a690b604956897019f86c22b7d2',
 'klipper/auto_xy_ratos_handoff_rc16.py':'780eb319a5b8c7bc21df4732d745c7d93f91ba8d799356cc26f1c007793caa07',
 'workers/rc16_prepare_worker.py':'6dc982298f97dad7c2001afd8e62ff766789963d67ef2f4c5929a06ce5430341',
 'vision/auto_xy_vision_worker.py':'b7170ac13b941cb2a13785df8bf935fc2ba6a48d6c1d61b00d42cffce89ed925',
 'vision/auto_xy_detector_rc16.py':'533523b8fe57b5d7d875af18c342cdf976b1e561166f4be71c241ce90db19ff3',
}
REPLACEMENTS={'klipper/auto_xy_ratos_handoff_rc16.py',
              'workers/rc16_prepare_worker.py'}
NEW={
 'workers/rc16_postprint_terminal_lab.py',
 'klipper/auto_xy_postprint_rc16.py',
 'klipper/auto_xy_postprint_rc16_supervised.py',
 'klipper/auto_xy_postprint_end_origin_rc16_lab.py',
 'klipper/auto_xy_postprint_cancel_interceptor_rc16_lab.py',
 'klipper/auto_xy_postprint_measure_rc16_lab.py',
 'klipper/auto_xy_postprint_supervised_rc16_lab.py',
 'config/auto_xy_postprint_rc16.cfg',
}
PAYLOAD=REPLACEMENTS|NEW
CONFIG='config/printer.cfg'
SCHEMA='rc16-postprint-v2-source-only'

SAVE_CONFIG_MARKER=b'#*# <---------------------- SAVE_CONFIG ---------------------->'

def with_postprint_include(cfg):
    """Insert config include BEFORE Klipper's immutable SAVE_CONFIG block.

    A non-#*# line after the autosave header makes Klipper discard the
    saved PID control and other automatically persisted calibration.
    Keep that block byte-for-byte unchanged; refuse unexpected format.
    This pure function has no file, printer or Klipper side effects.
    """
    need(isinstance(cfg,bytes) and len(cfg)<=MAX,
         'INVALID_ORIGINAL_PRINTER_CFG')
    need(b'[include auto_xy_postprint_rc16.cfg]' not in cfg,
         'CONFIG_ALREADY_INCLUDES_POSTPRINT')
    markers=[]
    offset=0
    for line in cfg.splitlines(keepends=True):
        if line.rstrip(b'\\r\\n')==SAVE_CONFIG_MARKER:
            markers.append(offset)
        offset+=len(line)
    need(len(markers)<=1,'MULTIPLE_SAVE_CONFIG_MARKERS')
    if not markers:
        return cfg+INCLUDE
    pos=markers[0]
    suffix=cfg[pos:]
    need(all((not line.strip() or
              line.startswith(b'#*#'))
             for line in suffix.splitlines()),
         'UNRECOGNISED_SAVE_CONFIG_TRAILER')
    return cfg[:pos]+INCLUDE+suffix



class Refused(RuntimeError):
    pass


def need(ok,why):
    if not ok:raise Refused(why)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def parent_safe(p):
    need(p.parent.is_dir() and not p.parent.is_symlink(),
         'MISSING_OR_LINKED_PARENT')
    for root in list(p.parents)[:-1]:
        need(not root.is_symlink(),'LINKED_ANCESTOR')


def read(p):
    parent_safe(p)
    info=p.lstat()
    need(stat.S_ISREG(info.st_mode) and info.st_nlink==1 and
         0<=info.st_size<=MAX,'UNTRUSTED_REGULAR_FILE')
    fd=os.open(str(p),os.O_RDONLY|getattr(os,'O_NOFOLLOW',0))
    with os.fdopen(fd,'rb') as f:
        b=os.fstat(f.fileno())
        need(b.st_dev==info.st_dev and b.st_ino==info.st_ino,
             'SOURCE_CHANGED_DURING_OPEN')
        raw=f.read(MAX+1)
        a=os.fstat(f.fileno())
    need(len(raw)<=MAX and
         (b.st_dev,b.st_ino,b.st_size,b.st_mtime_ns)==
         (a.st_dev,a.st_ino,a.st_size,a.st_mtime_ns),
         'SOURCE_CHANGED_DURING_READ')
    return raw,stat.S_IMODE(info.st_mode)


def fsync_parent(p):
    fd=os.open(str(p.parent),os.O_RDONLY|getattr(os,'O_DIRECTORY',0))
    try:os.fsync(fd)
    finally:os.close(fd)


def atomic(p,data,mode=0o644):
    parent_safe(p)
    need(isinstance(data,bytes) and len(data)<=MAX,'INVALID_WRITE_PAYLOAD')
    tmp=p.with_name('.'+p.name+'.rc16-'+secrets.token_hex(8))
    try:
        fd=os.open(str(tmp),os.O_WRONLY|os.O_CREAT|os.O_EXCL|
                   getattr(os,'O_NOFOLLOW',0),mode)
        with os.fdopen(fd,'wb') as f:
            os.fchmod(f.fileno(),mode)
            f.write(data);f.flush();os.fsync(f.fileno())
        os.replace(tmp,p)
        fsync_parent(p)
    finally:
        if tmp.exists():tmp.unlink()


class SourceTransaction:
    """Explicit source-only adapter for the PR45 phase state machine.

    roots keys: auto_xy, config, extras, backups.
    payload maps EXACT approved destination aliases to bytes. hashes
    maps identical aliases to pinned SHA256s. No arbitrary destinations.
    """
    def __init__(self,roots,payload,hashes):
        need(set(roots)=={'auto_xy','config','extras','backups'},
             'UNREVIEWED_ROOTS')
        need(set(payload)==PAYLOAD and set(hashes)==PAYLOAD,
             'UNREVIEWED_PAYLOAD')
        self.roots={k:Path(v) for k,v in roots.items()}
        self.payload=dict(payload)
        self.hashes=dict(hashes)
        for alias in PAYLOAD:
            need(isinstance(payload[alias],bytes) and
                 len(payload[alias])<=MAX and
                 len(hashes[alias])==64 and
                 sha(payload[alias])==hashes[alias],
                 'PAYLOAD_SHA_REFUSED')
        self.backup=None
        self.before={}
        self.entries=None
        self.phases=[]

    def path(self,alias):
        need(alias in ORIGINALS or alias in PAYLOAD or alias==CONFIG,
             'UNREVIEWED_DESTINATION')
        if alias.startswith('config/'):
            return self.roots['config']/alias.partition('/')[2]
        return self.roots['auto_xy']/alias

    def link(self):
        return self.roots['extras']/'auto_xy_postprint_rc16.py'

    def link_target(self):
        return str(self.roots['auto_xy']/'klipper/auto_xy_postprint_rc16.py')

    def preflight(self):
        """All file and hash checks READ ONLY, including unknown links."""
        for key in ('auto_xy','config','extras'):
            root=self.roots[key]
            need(root.is_dir() and not root.is_symlink(),'UNTRUSTED_ROOT')
            parent_safe(root/'_placeholder')
        for name in ('klipper','workers','vision'):
            d=self.roots['auto_xy']/name
            need(d.is_dir() and not d.is_symlink(),'UNTRUSTED_SOURCE_DIR')
        root=self.roots['backups']
        need(not root.is_symlink() and
             (not root.exists() or root.is_dir()),'UNTRUSTED_BACKUP_DIR')
        originals={}
        for alias,digest in ORIGINALS.items():
            raw,mode=read(self.path(alias))
            need(sha(raw)==digest,'ORIGINAL_SOURCE_HASH_MISMATCH')
            originals[alias]=(raw,mode)
        cfg,mode=read(self.path(CONFIG))
        need(b'[include auto_xy_postprint_rc16.cfg]' not in cfg,
             'CONFIG_ALREADY_INCLUDES_POSTPRINT')
        originals[CONFIG]=(cfg,mode)
        for alias in NEW:
            dst=self.path(alias)
            need(not dst.exists() and not dst.is_symlink(),
                 'UNKNOWN_POSTPRINT_FILE')
        need(not self.link().exists() and not self.link().is_symlink(),
             'UNKNOWN_KLIPPER_ADDON_LINK')
        self.before=originals
        return {'status':'EXACT_ORIGINAL_SOURCE_PREFLIGHT',
                'count':len(ORIGINALS),'printer_print_authorized':False}

    def _private_dir(self):
        if self.backup is None:
            root=self.roots['backups']
            if not root.exists():root.mkdir(mode=0o700)
            need(root.is_dir() and not root.is_symlink(),
                 'UNTRUSTED_BACKUP_DIR')
            need(stat.S_IMODE(root.stat().st_mode)&0o077==0,
                 'BACKUP_ROOT_NOT_PRIVATE')
            folder=root/(time.strftime('%Y%m%dT%H%M%S')+'-'+
                         secrets.token_hex(8))
            folder.mkdir(mode=0o700)
            fsync_parent(folder)
            self.backup=folder

    def durable_receipt(self,phase,record):
        self._private_dir()
        safe={k:record[k] for k in ('phase','source_state','runtime_state',
              'reason_code','printer_print_authorized',
              'postprint_motion_authorized')}
        need(safe['phase']==phase and len(phase)<=64 and
             isinstance(safe['reason_code'],str) and
             len(safe['reason_code'])<=70 and
             '/' not in safe['reason_code'],'UNTRUSTED_PHASE')
        # No raw private logs, printer.cfg, saved offsets or file data.
        next_phases=self.phases+[safe]
        blob=json.dumps({'format':SCHEMA,'phases':next_phases},
                        sort_keys=True,indent=2).encode()
        atomic(self.backup/'phase_receipt.json',blob,0o600)
        self.phases=next_phases

    def backup_originals(self):
        need(bool(self.before),'PREFLIGHT_NOT_EXECUTED')
        self._private_dir()
        entries={}
        for alias in sorted(PAYLOAD|{CONFIG}):
            exists=alias in REPLACEMENTS or alias==CONFIG
            if exists:
                old,mode=self.before[alias]
                now,now_mode=read(self.path(alias))
                need(old==now and mode==now_mode,
                     'ORIGINAL_CHANGED_SINCE_PREFLIGHT')
                backup='original_%02d'%len(entries)
                atomic(self.backup/backup,old,0o600)
                original=sha(old)
            else:
                dst=self.path(alias)
                need(not dst.exists() and not dst.is_symlink(),
                     'UNKNOWN_NEW_FILE_BEFORE_BACKUP')
                backup=None;mode=None;original=None
            candidate=self.new_bytes(alias)
            entries[alias]={'existed':exists,'mode':mode,
                            'backup':backup,'before':original,
                            'after':sha(candidate)}
        self.entries=entries
        self._backup_index()
        return {'backed_up':sum(e['existed'] for e in entries.values()),
                'printer_print_authorized':False}

    def resume_private_backup(self,receipt_path):
        """Read-only recovery of a source-only transactional backup.

        Validate exact fixed layout, allowed aliases, candidate source
        revision and original private backups. A killed installer cannot
        rely on in-memory source snapshots. Never overwrite owner changes.
        """
        path=Path(receipt_path)
        root=self.roots['backups']
        need(path.name=='phase_receipt.json' and
             path.parent.parent==root and
             path.parent.name not in ('.','..') and
             not path.parent.is_symlink() and path.parent.is_dir() and
             root.is_dir() and not root.is_symlink(),
             'UNTRUSTED_PRIVATE_RECEIPT_PATH')
        need(stat.S_IMODE(path.parent.stat().st_mode)&0o077==0,
             'BACKUP_FOLDER_NOT_PRIVATE')
        raw,_=read(path)
        receipt=json.loads(raw.decode('utf-8'))
        need(isinstance(receipt,dict) and
             receipt.get('format')==SCHEMA and
             isinstance(receipt.get('phases'),list) and
             0<len(receipt['phases'])<=64,
             'UNKNOWN_OR_EMPTY_PHASE_RECEIPT')
        index_raw,_=read(path.parent/'source_receipt.json')
        index=json.loads(index_raw.decode('utf-8'))
        need(isinstance(index,dict) and
             index.get('format')==SCHEMA and
             isinstance(index.get('entries'),dict) and
             set(index['entries'])==PAYLOAD|{CONFIG},
             'INVALID_PRIVATE_SOURCE_INDEX')
        items=index['entries']
        originals={}
        for idx,alias in enumerate(sorted(PAYLOAD|{CONFIG})):
            item=items[alias]
            need(isinstance(item,dict) and
                 set(item)=={'existed','mode','backup','before','after'},
                 'INVALID_BACKUP_INDEX_ENTRY')
            expected_exists=alias in REPLACEMENTS or alias==CONFIG
            need(item['existed'] is expected_exists,
                 'UNEXPECTED_OLD_FILE_PROVENANCE')
            if alias in PAYLOAD:
                need(item['after']==sha(self.payload[alias]),
                     'BACKUP_FOR_DIFFERENT_RELEASE')
            if expected_exists:
                need(item['backup']=='original_%02d'%idx and
                     isinstance(item['mode'],int) and
                     0<=item['mode']<=0o777 and
                     isinstance(item['before'],str) and
                     len(item['before'])==64,
                     'INVALID_ORIGINAL_SOURCE_RECORD')
                original,_=read(path.parent/item['backup'])
                need(sha(original)==item['before'],
                     'PRIVATE_BACKUP_HASH_MISMATCH')
                if alias in ORIGINALS:
                    need(sha(original)==ORIGINALS[alias],
                         'UNRECOGNISED_ORIGINAL_BACKUP')
                originals[alias]=(original,item['mode'])
            else:
                need(item['backup'] is None and item['mode'] is None and
                     item['before'] is None,
                     'UNEXPECTED_NEW_FILE_BACKUP_METADATA')
        cfg=originals[CONFIG][0]
        need(items[CONFIG]['after']==sha(with_postprint_include(cfg)),
             'PRINTER_CONFIG_BACKUP_CONFLICT')
        self.backup=path.parent
        self.before=originals
        self.entries=items
        self.phases=receipt['phases']
        return {'status':'PRIVATE_ORIGINALS_VERIFIED_FOR_RECOVERY',
                'source_restored':False,'runtime_verified':False,
                'printer_print_authorized':False}

    def _backup_index(self):
        need(self.entries is not None,'BACKUP_NOT_READY')
        raw=json.dumps({'format':SCHEMA,'entries':self.entries},
                       sort_keys=True,indent=2).encode()
        atomic(self.backup/'source_receipt.json',raw,0o600)
        for item in self.entries.values():
            if item['existed']:
                b,_=read(self.backup/item['backup'])
                need(sha(b)==item['before'],'BACKUP_HASH_MISMATCH')

    def new_bytes(self,alias):
        return (with_postprint_include(self.before[CONFIG][0])
                if alias==CONFIG else self.payload[alias])

    def preapply(self):
        """Refuse changing original files or surprises AFTER backup."""
        need(self.entries is not None,'BACKUP_REQUIRED')
        for alias,(raw,mode) in self.before.items():
            current,current_mode=read(self.path(alias))
            need(current==raw and current_mode==mode,
                 'SOURCE_CHANGED_AFTER_BACKUP')
        for alias in NEW:
            dst=self.path(alias)
            need(not dst.exists() and not dst.is_symlink(),
                 'NEW_SOURCE_RACE')
        need(not self.link().exists() and not self.link().is_symlink(),
             'KLIPPER_LINK_RACE')

    def apply_new_sources(self):
        self.preapply()
        # Install config include last; the original protected gate is
        # never replaced. No printer motion/service action occurs here.
        order=(sorted(NEW)+['workers/rc16_prepare_worker.py',
               'klipper/auto_xy_ratos_handoff_rc16.py',CONFIG])
        for alias in order:
            mode=self.entries[alias]['mode'] or 0o644
            atomic(self.path(alias),self.new_bytes(alias),mode)
            data,_=read(self.path(alias))
            need(sha(data)==self.entries[alias]['after'],
                 'INSTALLED_SOURCE_HASH_MISMATCH')
        link=self.link()
        need(not link.exists() and not link.is_symlink(),
             'EXTRA_LINK_APPEARED')
        parent_safe(link)
        link.symlink_to(self.link_target())
        fsync_parent(link)
        self.verify_new_sources()

    def verify_new_sources(self):
        need(self.entries is not None,'BACKUP_REQUIRED')
        for alias,item in self.entries.items():
            data,mode=read(self.path(alias))
            need(sha(data)==item['after'] and
                 mode==(item['mode'] or 0o644),
                 'NEW_SOURCE_MISMATCH')
        need(self.link().is_symlink() and
             os.readlink(self.link())==self.link_target(),
             'KLIPPER_EXTRA_LINK_MISMATCH')

    def _prevalidate_restore(self):
        """Preflight EVERY restore target before ANY restoration write."""
        self._backup_index()
        for alias,item in self.entries.items():
            dst=self.path(alias)
            if not dst.exists():
                need(not dst.is_symlink() and not item['existed'],
                     'ORIGINAL_MISSING_BEFORE_ROLLBACK')
                continue
            data,_=read(dst)
            need(sha(data) in
                 ([item['after'],item['before']]
                  if item['existed'] else [item['after']]),
                 'OWNER_EDIT_OR_UNKNOWN_FILE_REFUSE_ROLLBACK')
        link=self.link()
        # A dangling symlink returns exists() == False! It must not be
        # silently treated as an absent link and then unlinked, because an
        # operator may have added a different symlink while installing.
        need((not link.exists() and not link.is_symlink()) or (
            link.is_symlink() and os.readlink(link)==self.link_target()),
            'UNKNOWN_LINK_REFUSE_ROLLBACK')

    def restore_sources(self):
        need(self.entries is not None,'BACKUP_REQUIRED')
        self._prevalidate_restore()
        link=self.link()
        if link.is_symlink():
            link.unlink();fsync_parent(link)
        order=[CONFIG,'klipper/auto_xy_ratos_handoff_rc16.py',
               'workers/rc16_prepare_worker.py']+sorted(NEW,reverse=True)
        for alias in order:
            item=self.entries[alias]
            dst=self.path(alias)
            if item['existed']:
                previous,_=read(self.backup/item['backup'])
                need(sha(previous)==item['before'],
                     'PRIVATE_ORIGINAL_BACKUP_CHANGED')
                current,current_mode=read(dst)
                # A byte-identical original with the wrong filesystem mode
                # still needs exact restoration; never report recovered
                # ownership/permissions from a digest check alone.
                if (sha(current)!=item['before'] or
                        current_mode!=item['mode']):
                    atomic(dst,previous,item['mode'])
            elif dst.exists():
                data,_=read(dst)
                need(sha(data)==item['after'],
                     'SOURCE_CHANGED_DURING_RESTORE')
                dst.unlink();fsync_parent(dst)
        self.verify_original_sources()

    def verify_original_sources(self):
        need(self.entries is not None,'BACKUP_REQUIRED')
        for alias,item in self.entries.items():
            dst=self.path(alias)
            if item['existed']:
                data,mode=read(dst)
                need(sha(data)==item['before'] and mode==item['mode'],
                     'EXACT_ORIGINAL_NOT_RESTORED')
            else:
                need(not dst.exists() and not dst.is_symlink(),
                     'EXPERIMENTAL_FILE_REMAINS')
        need(not self.link().exists() and not self.link().is_symlink(),
             'EXPERIMENTAL_LINK_REMAINS')
        for alias,digest in ORIGINALS.items():
            data,_=read(self.path(alias))
            need(sha(data)==digest,'PROTECTED_SOURCE_ORIGINAL_MISMATCH')
        return {'source_state':'ORIGINAL_HASHES_VERIFIED',
                'runtime_state':'NOT_CHECKED',
                'printer_print_authorized':False}
