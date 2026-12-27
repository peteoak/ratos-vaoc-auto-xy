#!/usr/bin/env python3
"""AutoXY RC16: NEW source-pinned owner-supervised postprint installer v2.1.

THIS IS A SUPERVISED BETA, NOT A PHYSICAL PRINTER TEST. All safety-critical
source/cancellation/handoff checks must pass after Klipper restart. The
operator accepts responsibility for keeping the printer idle and preventing
ALL new print starts throughout installation and rollback; the program does
NOT provide an exclusive print-start lock. It refuses busy/status-unknown
states at preflight and immediately before writing, but cannot enforce the
operator's no-new-prints promise across clients.

The historical PR40 installer AND previous failed v2 installer are SUSPENDED.
Never use that old installer. This is new independently pinned code.

The bundled source-only components are verified on every invocation against
their exact Git blob IDs from a reviewed immutable GitHub source commit.
Install downloads the ten separately pinned candidate payloads and stores
an authenticated PRIVATE local recovery copy before source modification.
Rollback can use the local receipt/candidate copies without internet.

No camera capture, G-code, heater, motor or saved offset modification by the
installer. Native VAOC on selected prints is a separate owner-supervised
post-install action.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import types
from urllib.parse import quote
from urllib.request import urlopen

BUNDLED_SOURCE_COMMIT='f070aaf91991a6687c658511d7e377562a933cb9'
BUNDLED_HASHES = {
  "auto_xy_postprint_install_transaction_rc16": "f8cd70027cd9aa4804c4457ead1f3860ade4ab5f",
  "auto_xy_postprint_file_adapter_rc16": "7e64b7d356aa53590c1d940256fc2c05ec3e619e",
  "auto_xy_postprint_pinned_sources_rc16": "4ee7cb560ff7ca19c00d00fbae936193ca00b825",
  "auto_xy_postprint_release_gate_rc16": "4d91a553103c785377c401580aaf98ab0a0d0456",
  "auto_xy_postprint_release_coordinator_rc16": "2fd07991d7cd6b5d88e61f4e068f752b51d7bf36",
  "auto_xy_postprint_service_generation_rc16": "05df17c8b8745f1f29e65208ece21e42383f0d69"
}
BUNDLED_SOURCES = {
  "auto_xy_postprint_install_transaction_rc16": "\"\"\"RC16 postprint installer TRANSACTION STATE MACHINE (source-only).\n\nNo privileged actions, network, printer APIs, service or filesystem I/O.\nAll operations are supplied by a future source-pinned adapter. Crucially,\nsource restore and Klipper service restart are SEPARATE facts, persisted in\nindependent phases. Historical PR40 reported rollback failure even when\nfile restoration succeeded but the subsequent service restart refused.\n\nImporting or calling this module alone does not authorize a deployment.\nNo release installer uses this code until exact-source qualification.\nIt validates operation order and truthful receipt phases only.\n\nPython 3.9. No unbounded retries or unguarded catch-and-continue.\n\"\"\"\nimport re\n\nPHASES={\n    'PRECHECK', 'READ_ONLY_PREFLIGHT_PASS', 'BACKUP_FAILED', 'BACKUP_COMPLETE',\n    'PREAPPLY_REFUSED', 'SOURCE_INSTALL_IN_PROGRESS', 'SOURCES_INSTALLED',\n    'SERVICE_START_REQUESTED', 'VERIFY_NEW_RUNTIME',\n    'NEW_RUNTIME_VERIFIED', 'INSTALL_FAILED',\n    'RESTORE_ORIGINAL_SOURCES_IN_PROGRESS', 'SOURCE_RESTORE_FAILED',\n    'ORIGINAL_SOURCES_RESTORED', 'ORIGINAL_SOURCE_RESTORE_UNVERIFIED',\n    'ORIGINAL_SERVICE_RESTART_REQUESTED', 'ORIGINAL_RUNTIME_CHECK_REQUESTED',\n    'ORIGINAL_RUNTIME_VERIFIED', 'ORIGINAL_RUNTIME_NOT_VERIFIED',\n}\n_SAFE_REASON=re.compile(r'[^A-Za-z0-9_ ]+')\n# Only fixed, code-owned restart failure reasons are permitted in private\n# receipts. Exception text from any other source may include credentials,\n# G-code, private path names or camera setup and is NEVER persisted.\n_SAFE_RESTART_REASON=re.compile(\n    r'^KLIPPER_RESTART_(?:'\n    r'NONZERO_EXIT_[0-9]{1,3}|'\n    r'TIMEOUT|OSERROR|COMMAND_MISSING|SUBPROCESS_FAILURE|'\n    r'NO_NEW_SERVICE_GENERATION|SERVICE_QUERY_UNAVAILABLE|BASELINE_NOT_RUNNING'\n    r')\n\n\nclass TransactionRefused(RuntimeError):\n    def __init__(self, result):\n        self.result=result\n        super().__init__(result['phase']+': '+str(result.get('reason_code','REFUSED')))\n\n\ndef _reason(exc):\n    # Preserve only our explicit, allowlisted restart-failure code. This\n    # distinguishes a timed-out systemctl, a nonzero exit and a missing\n    # executable without leaking sudo output or any user data. The old\n    # release logged only \"InstallerRefused\" for both restart attempts.\n    if type(exc).__name__=='InstallerRefused':\n        proposed=str(exc)\n        if _SAFE_RESTART_REASON.fullmatch(proposed):\n            return proposed\n    # Never include arbitrary exception text, source paths, credentials,\n    # private logs, printer.cfg content or camera data.\n    return _SAFE_REASON.sub('_',type(exc).__name__)[:70]\n\n\ndef orchestrate(*, prove_idle_and_restart_capability,\n                backup_originals, apply_new_sources, restart_klipper,\n                verify_new_runtime, restore_sources,\n                verify_original_sources, verify_original_runtime,\n                durable_receipt, before_apply=None):\n    \"\"\"Run a fail-safe transition plan with a caller-owned durable journal.\n\n    Every callback is a named, synchronous action that must raise on failure.\n    durable_receipt(phase, metadata) must atomically commit the phase to\n    private storage, and must not silently return without persisting it.\n    All physical idle, source-hash, backup and service checks are performed\n    by a future independently audited caller; these are NOT proof of that\n    caller's correctness.\n\n    Success returns a dict with source/runtime states. Any incomplete\n    installation or recovery raises TransactionRefused with separate source\n    and runtime statuses. No print authorization is ever returned.\n    \"\"\"\n    def commit(phase, **facts):\n        if phase not in PHASES:\n            raise ValueError('Unknown transaction phase')\n        payload={\n            'phase':phase,\n            'source_state':facts.get('source_state','UNVERIFIED'),\n            'runtime_state':facts.get('runtime_state','UNVERIFIED'),\n            'reason_code':facts.get('reason_code',''),\n            'printer_print_authorized':False,\n            'postprint_motion_authorized':False,\n        }\n        durable_receipt(phase,dict(payload))\n        return payload\n\n    # All prechecks are READ ONLY. Restart capability check must be\n    # completed before any source mutation or new service command.\n    try:\n        prove_idle_and_restart_capability()\n    except Exception as exc:\n        raise TransactionRefused({\n            'phase':'PRECHECK',\n            'source_state':'UNMODIFIED_BY_THIS_TRANSACTION',\n            'runtime_state':'UNVERIFIED',\n            'reason_code':_reason(exc),\n            'printer_print_authorized':False,\n            'postprint_motion_authorized':False,\n        })\n    commit('READ_ONLY_PREFLIGHT_PASS',\n           source_state='ORIGINAL_PRESUMED',\n           runtime_state='ORIGINAL_RUNTIME_CONFIRMED')\n    # Backup/receipt failures must prevent file replacement. Never run\n    # restart/restore just because an initial backup was incomplete.\n    try:\n        backup_originals()\n        commit('BACKUP_COMPLETE',\n               source_state='ORIGINAL_BACKED_UP',\n               runtime_state='ORIGINAL_RUNTIME_CONFIRMED')\n    except Exception as exc:\n        reason=_reason(exc)\n        try:\n            record=commit('BACKUP_FAILED',\n                          source_state='UNMODIFIED_BY_THIS_TRANSACTION',\n                          runtime_state='ORIGINAL_RUNTIME_CONFIRMED',\n                          reason_code=reason)\n        except Exception:\n            record={'phase':'BACKUP_FAILED',\n                    'source_state':'UNMODIFIED_BY_THIS_TRANSACTION',\n                    'runtime_state':'ORIGINAL_RUNTIME_CONFIRMED',\n                    'reason_code':'PRIVATE_BACKUP_OR_RECEIPT_FAILED',\n                    'printer_print_authorized':False,\n                    'postprint_motion_authorized':False}\n        raise TransactionRefused(record)\n\n    # Re-read active printer state AFTER the private backup, BEFORE touching\n    # a single live source byte. If the printer became busy, there is\n    # nothing to restore and NO Klipper restart may be requested. This\n    # explicitly prevents the previous test-path hazard: an idle check\n    # that fails inside apply_new_sources would otherwise invoke a\n    # destructive rollback/service restart while a new print was running.\n    try:\n        if before_apply is not None:\n            before_apply()\n    except Exception as exc:\n        try:\n            record=commit('PREAPPLY_REFUSED',\n                          source_state='UNMODIFIED_BY_THIS_TRANSACTION',\n                          runtime_state='ORIGINAL_RUNTIME_UNCHANGED',\n                          reason_code=_reason(exc))\n        except Exception:\n            record={'phase':'PREAPPLY_REFUSED',\n                    'source_state':'UNMODIFIED_BY_THIS_TRANSACTION',\n                    'runtime_state':'ORIGINAL_RUNTIME_UNCHANGED',\n                    'reason_code':'RECEIPT_WRITE_FAILED',\n                    'printer_print_authorized':False,\n                    'postprint_motion_authorized':False}\n        raise TransactionRefused(record)\n\n    try:\n        commit('SOURCE_INSTALL_IN_PROGRESS',\n               source_state='MAY_BE_PARTIAL',\n               runtime_state='ORIGINAL_RUNTIME_CONFIRMED')\n        apply_new_sources()\n        commit('SOURCES_INSTALLED',\n               source_state='NEW_SOURCE_VERIFIED')\n        commit('SERVICE_START_REQUESTED',\n               source_state='NEW_SOURCE_VERIFIED')\n        restart_klipper()\n        commit('VERIFY_NEW_RUNTIME',\n               source_state='NEW_SOURCE_VERIFIED')\n        verify_new_runtime()\n        return commit('NEW_RUNTIME_VERIFIED',\n                      source_state='NEW_SOURCE_VERIFIED',\n                      runtime_state='NEW_RUNTIME_CONFIRMED')\n    except Exception as original_error:\n        primary_reason=_reason(original_error)\n        try:\n            commit('INSTALL_FAILED',\n                   source_state='MAY_BE_PARTIAL',\n                   reason_code=primary_reason)\n            commit('RESTORE_ORIGINAL_SOURCES_IN_PROGRESS',\n                   source_state='MAY_BE_PARTIAL',\n                   reason_code=primary_reason)\n        except Exception:\n            # Cannot safely continue if the durable journal fails.\n            raise TransactionRefused({\n                'phase':'ORIGINAL_SOURCE_RESTORE_UNVERIFIED',\n                'source_state':'MAY_BE_PARTIAL',\n                'runtime_state':'UNVERIFIED',\n                'reason_code':'RECEIPT_WRITE_FAILED',\n                'printer_print_authorized':False,\n                'postprint_motion_authorized':False,\n            })\n        try:\n            restore_sources()\n        except Exception as restore_error:\n            result=commit('SOURCE_RESTORE_FAILED',\n                          source_state='MAY_BE_PARTIAL',\n                          reason_code=_reason(restore_error))\n            raise TransactionRefused(result)\n        try:\n            verify_original_sources()\n        except Exception as verify_error:\n            result=commit('ORIGINAL_SOURCE_RESTORE_UNVERIFIED',\n                          source_state='UNKNOWN',\n                          reason_code=_reason(verify_error))\n            raise TransactionRefused(result)\n        # Persist the *fact* of restored originals BEFORE trying to start\n        # Klipper again; PR40 conflated a failed restart with failed restore.\n        commit('ORIGINAL_SOURCES_RESTORED',\n               source_state='ORIGINAL_HASHES_VERIFIED',\n               reason_code=primary_reason)\n        try:\n            commit('ORIGINAL_SERVICE_RESTART_REQUESTED',\n                   source_state='ORIGINAL_HASHES_VERIFIED',\n                   reason_code=primary_reason)\n            restart_klipper()\n            commit('ORIGINAL_RUNTIME_CHECK_REQUESTED',\n                   source_state='ORIGINAL_HASHES_VERIFIED',\n                   reason_code=primary_reason)\n            verify_original_runtime()\n        except Exception as restart_or_verify_error:\n            result=commit('ORIGINAL_RUNTIME_NOT_VERIFIED',\n                          source_state='ORIGINAL_HASHES_VERIFIED',\n                          runtime_state='UNVERIFIED',\n                          reason_code=_reason(restart_or_verify_error))\n            raise TransactionRefused(result)\n        result=commit('ORIGINAL_RUNTIME_VERIFIED',\n                      source_state='ORIGINAL_HASHES_VERIFIED',\n                      runtime_state='ORIGINAL_RUNTIME_CONFIRMED',\n                      reason_code=primary_reason)\n        raise TransactionRefused(result)\n)\n\n\nclass TransactionRefused(RuntimeError):\n    def __init__(self, result):\n        self.result=result\n        super().__init__(result['phase']+': '+str(result.get('reason_code','REFUSED')))\n\n\ndef _reason(exc):\n    # Preserve only our explicit, allowlisted restart-failure code. This\n    # distinguishes a timed-out systemctl, a nonzero exit and a missing\n    # executable without leaking sudo output or any user data. The old\n    # release logged only \"InstallerRefused\" for both restart attempts.\n    if type(exc).__name__=='InstallerRefused':\n        proposed=str(exc)\n        if _SAFE_RESTART_REASON.fullmatch(proposed):\n            return proposed\n    # Never include arbitrary exception text, source paths, credentials,\n    # private logs, printer.cfg content or camera data.\n    return _SAFE_REASON.sub('_',type(exc).__name__)[:70]\n\n\ndef orchestrate(*, prove_idle_and_restart_capability,\n                backup_originals, apply_new_sources, restart_klipper,\n                verify_new_runtime, restore_sources,\n                verify_original_sources, verify_original_runtime,\n                durable_receipt, before_apply=None):\n    \"\"\"Run a fail-safe transition plan with a caller-owned durable journal.\n\n    Every callback is a named, synchronous action that must raise on failure.\n    durable_receipt(phase, metadata) must atomically commit the phase to\n    private storage, and must not silently return without persisting it.\n    All physical idle, source-hash, backup and service checks are performed\n    by a future independently audited caller; these are NOT proof of that\n    caller's correctness.\n\n    Success returns a dict with source/runtime states. Any incomplete\n    installation or recovery raises TransactionRefused with separate source\n    and runtime statuses. No print authorization is ever returned.\n    \"\"\"\n    def commit(phase, **facts):\n        if phase not in PHASES:\n            raise ValueError('Unknown transaction phase')\n        payload={\n            'phase':phase,\n            'source_state':facts.get('source_state','UNVERIFIED'),\n            'runtime_state':facts.get('runtime_state','UNVERIFIED'),\n            'reason_code':facts.get('reason_code',''),\n            'printer_print_authorized':False,\n            'postprint_motion_authorized':False,\n        }\n        durable_receipt(phase,dict(payload))\n        return payload\n\n    # All prechecks are READ ONLY. Restart capability check must be\n    # completed before any source mutation or new service command.\n    try:\n        prove_idle_and_restart_capability()\n    except Exception as exc:\n        raise TransactionRefused({\n            'phase':'PRECHECK',\n            'source_state':'UNMODIFIED_BY_THIS_TRANSACTION',\n            'runtime_state':'UNVERIFIED',\n            'reason_code':_reason(exc),\n            'printer_print_authorized':False,\n            'postprint_motion_authorized':False,\n        })\n    commit('READ_ONLY_PREFLIGHT_PASS',\n           source_state='ORIGINAL_PRESUMED',\n           runtime_state='ORIGINAL_RUNTIME_CONFIRMED')\n    # Backup/receipt failures must prevent file replacement. Never run\n    # restart/restore just because an initial backup was incomplete.\n    try:\n        backup_originals()\n        commit('BACKUP_COMPLETE',\n               source_state='ORIGINAL_BACKED_UP',\n               runtime_state='ORIGINAL_RUNTIME_CONFIRMED')\n    except Exception as exc:\n        reason=_reason(exc)\n        try:\n            record=commit('BACKUP_FAILED',\n                          source_state='UNMODIFIED_BY_THIS_TRANSACTION',\n                          runtime_state='ORIGINAL_RUNTIME_CONFIRMED',\n                          reason_code=reason)\n        except Exception:\n            record={'phase':'BACKUP_FAILED',\n                    'source_state':'UNMODIFIED_BY_THIS_TRANSACTION',\n                    'runtime_state':'ORIGINAL_RUNTIME_CONFIRMED',\n                    'reason_code':'PRIVATE_BACKUP_OR_RECEIPT_FAILED',\n                    'printer_print_authorized':False,\n                    'postprint_motion_authorized':False}\n        raise TransactionRefused(record)\n\n    # Re-read active printer state AFTER the private backup, BEFORE touching\n    # a single live source byte. If the printer became busy, there is\n    # nothing to restore and NO Klipper restart may be requested. This\n    # explicitly prevents the previous test-path hazard: an idle check\n    # that fails inside apply_new_sources would otherwise invoke a\n    # destructive rollback/service restart while a new print was running.\n    try:\n        if before_apply is not None:\n            before_apply()\n    except Exception as exc:\n        try:\n            record=commit('PREAPPLY_REFUSED',\n                          source_state='UNMODIFIED_BY_THIS_TRANSACTION',\n                          runtime_state='ORIGINAL_RUNTIME_UNCHANGED',\n                          reason_code=_reason(exc))\n        except Exception:\n            record={'phase':'PREAPPLY_REFUSED',\n                    'source_state':'UNMODIFIED_BY_THIS_TRANSACTION',\n                    'runtime_state':'ORIGINAL_RUNTIME_UNCHANGED',\n                    'reason_code':'RECEIPT_WRITE_FAILED',\n                    'printer_print_authorized':False,\n                    'postprint_motion_authorized':False}\n        raise TransactionRefused(record)\n\n    try:\n        commit('SOURCE_INSTALL_IN_PROGRESS',\n               source_state='MAY_BE_PARTIAL',\n               runtime_state='ORIGINAL_RUNTIME_CONFIRMED')\n        apply_new_sources()\n        commit('SOURCES_INSTALLED',\n               source_state='NEW_SOURCE_VERIFIED')\n        commit('SERVICE_START_REQUESTED',\n               source_state='NEW_SOURCE_VERIFIED')\n        restart_klipper()\n        commit('VERIFY_NEW_RUNTIME',\n               source_state='NEW_SOURCE_VERIFIED')\n        verify_new_runtime()\n        return commit('NEW_RUNTIME_VERIFIED',\n                      source_state='NEW_SOURCE_VERIFIED',\n                      runtime_state='NEW_RUNTIME_CONFIRMED')\n    except Exception as original_error:\n        primary_reason=_reason(original_error)\n        try:\n            commit('INSTALL_FAILED',\n                   source_state='MAY_BE_PARTIAL',\n                   reason_code=primary_reason)\n            commit('RESTORE_ORIGINAL_SOURCES_IN_PROGRESS',\n                   source_state='MAY_BE_PARTIAL',\n                   reason_code=primary_reason)\n        except Exception:\n            # Cannot safely continue if the durable journal fails.\n            raise TransactionRefused({\n                'phase':'ORIGINAL_SOURCE_RESTORE_UNVERIFIED',\n                'source_state':'MAY_BE_PARTIAL',\n                'runtime_state':'UNVERIFIED',\n                'reason_code':'RECEIPT_WRITE_FAILED',\n                'printer_print_authorized':False,\n                'postprint_motion_authorized':False,\n            })\n        try:\n            restore_sources()\n        except Exception as restore_error:\n            result=commit('SOURCE_RESTORE_FAILED',\n                          source_state='MAY_BE_PARTIAL',\n                          reason_code=_reason(restore_error))\n            raise TransactionRefused(result)\n        try:\n            verify_original_sources()\n        except Exception as verify_error:\n            result=commit('ORIGINAL_SOURCE_RESTORE_UNVERIFIED',\n                          source_state='UNKNOWN',\n                          reason_code=_reason(verify_error))\n            raise TransactionRefused(result)\n        # Persist the *fact* of restored originals BEFORE trying to start\n        # Klipper again; PR40 conflated a failed restart with failed restore.\n        commit('ORIGINAL_SOURCES_RESTORED',\n               source_state='ORIGINAL_HASHES_VERIFIED',\n               reason_code=primary_reason)\n        try:\n            commit('ORIGINAL_SERVICE_RESTART_REQUESTED',\n                   source_state='ORIGINAL_HASHES_VERIFIED',\n                   reason_code=primary_reason)\n            restart_klipper()\n            commit('ORIGINAL_RUNTIME_CHECK_REQUESTED',\n                   source_state='ORIGINAL_HASHES_VERIFIED',\n                   reason_code=primary_reason)\n            verify_original_runtime()\n        except Exception as restart_or_verify_error:\n            result=commit('ORIGINAL_RUNTIME_NOT_VERIFIED',\n                          source_state='ORIGINAL_HASHES_VERIFIED',\n                          runtime_state='UNVERIFIED',\n                          reason_code=_reason(restart_or_verify_error))\n            raise TransactionRefused(result)\n        result=commit('ORIGINAL_RUNTIME_VERIFIED',\n                      source_state='ORIGINAL_HASHES_VERIFIED',\n                      runtime_state='ORIGINAL_RUNTIME_CONFIRMED',\n                      reason_code=primary_reason)\n        raise TransactionRefused(result)\n",
  "auto_xy_postprint_file_adapter_rc16": "\"\"\"RC16 source-only postprint file transaction adapter. Python 3.9.\n\nNo network, sudo, service, Klipper, G-code, camera, motor or offset actions.\nNot connected to a live CLI. Restricted exact source allowlist, private\nsource backups, hash-checked atomic writes and rollback, and durable receipts.\nActual printer idle, pin download and restart checks belong to a separately\nreviewed release adapter; this module does not authorize any installation.\n\"\"\"\nimport hashlib\nimport json\nimport os\nfrom pathlib import Path\nimport secrets\nimport stat\nimport time\n\nMAX=3*1024*1024\nINCLUDE=b'\\n[include auto_xy_postprint_rc16.cfg]\\n'\nORIGINALS={\n 'klipper/auto_xy_gate.py':'6d792c1c350cfe90d9f1bc9f9ed04ac2d0488a690b604956897019f86c22b7d2',\n 'klipper/auto_xy_ratos_handoff_rc16.py':'780eb319a5b8c7bc21df4732d745c7d93f91ba8d799356cc26f1c007793caa07',\n 'workers/rc16_prepare_worker.py':'6dc982298f97dad7c2001afd8e62ff766789963d67ef2f4c5929a06ce5430341',\n 'vision/auto_xy_vision_worker.py':'b7170ac13b941cb2a13785df8bf935fc2ba6a48d6c1d61b00d42cffce89ed925',\n 'vision/auto_xy_detector_rc16.py':'533523b8fe57b5d7d875af18c342cdf976b1e561166f4be71c241ce90db19ff3',\n}\nREPLACEMENTS={'klipper/auto_xy_ratos_handoff_rc16.py',\n              'workers/rc16_prepare_worker.py'}\nNEW={\n 'workers/rc16_postprint_terminal_lab.py',\n 'klipper/auto_xy_postprint_rc16.py',\n 'klipper/auto_xy_postprint_rc16_supervised.py',\n 'klipper/auto_xy_postprint_end_origin_rc16_lab.py',\n 'klipper/auto_xy_postprint_cancel_interceptor_rc16_lab.py',\n 'klipper/auto_xy_postprint_measure_rc16_lab.py',\n 'klipper/auto_xy_postprint_supervised_rc16_lab.py',\n 'config/auto_xy_postprint_rc16.cfg',\n}\nPAYLOAD=REPLACEMENTS|NEW\nCONFIG='config/printer.cfg'\nSCHEMA='rc16-postprint-v2-source-only'\n\n\nclass Refused(RuntimeError):\n    pass\n\n\ndef need(ok,why):\n    if not ok:raise Refused(why)\n\n\ndef sha(b):\n    return hashlib.sha256(b).hexdigest()\n\n\ndef parent_safe(p):\n    need(p.parent.is_dir() and not p.parent.is_symlink(),\n         'MISSING_OR_LINKED_PARENT')\n    for root in list(p.parents)[:-1]:\n        need(not root.is_symlink(),'LINKED_ANCESTOR')\n\n\ndef read(p):\n    parent_safe(p)\n    info=p.lstat()\n    need(stat.S_ISREG(info.st_mode) and info.st_nlink==1 and\n         0<=info.st_size<=MAX,'UNTRUSTED_REGULAR_FILE')\n    fd=os.open(str(p),os.O_RDONLY|getattr(os,'O_NOFOLLOW',0))\n    with os.fdopen(fd,'rb') as f:\n        b=os.fstat(f.fileno())\n        need(b.st_dev==info.st_dev and b.st_ino==info.st_ino,\n             'SOURCE_CHANGED_DURING_OPEN')\n        raw=f.read(MAX+1)\n        a=os.fstat(f.fileno())\n    need(len(raw)<=MAX and\n         (b.st_dev,b.st_ino,b.st_size,b.st_mtime_ns)==\n         (a.st_dev,a.st_ino,a.st_size,a.st_mtime_ns),\n         'SOURCE_CHANGED_DURING_READ')\n    return raw,stat.S_IMODE(info.st_mode)\n\n\ndef fsync_parent(p):\n    fd=os.open(str(p.parent),os.O_RDONLY|getattr(os,'O_DIRECTORY',0))\n    try:os.fsync(fd)\n    finally:os.close(fd)\n\n\ndef atomic(p,data,mode=0o644):\n    parent_safe(p)\n    need(isinstance(data,bytes) and len(data)<=MAX,'INVALID_WRITE_PAYLOAD')\n    tmp=p.with_name('.'+p.name+'.rc16-'+secrets.token_hex(8))\n    try:\n        fd=os.open(str(tmp),os.O_WRONLY|os.O_CREAT|os.O_EXCL|\n                   getattr(os,'O_NOFOLLOW',0),mode)\n        with os.fdopen(fd,'wb') as f:\n            os.fchmod(f.fileno(),mode)\n            f.write(data);f.flush();os.fsync(f.fileno())\n        os.replace(tmp,p)\n        fsync_parent(p)\n    finally:\n        if tmp.exists():tmp.unlink()\n\n\nclass SourceTransaction:\n    \"\"\"Explicit source-only adapter for the PR45 phase state machine.\n\n    roots keys: auto_xy, config, extras, backups.\n    payload maps EXACT approved destination aliases to bytes. hashes\n    maps identical aliases to pinned SHA256s. No arbitrary destinations.\n    \"\"\"\n    def __init__(self,roots,payload,hashes):\n        need(set(roots)=={'auto_xy','config','extras','backups'},\n             'UNREVIEWED_ROOTS')\n        need(set(payload)==PAYLOAD and set(hashes)==PAYLOAD,\n             'UNREVIEWED_PAYLOAD')\n        self.roots={k:Path(v) for k,v in roots.items()}\n        self.payload=dict(payload)\n        self.hashes=dict(hashes)\n        for alias in PAYLOAD:\n            need(isinstance(payload[alias],bytes) and\n                 len(payload[alias])<=MAX and\n                 len(hashes[alias])==64 and\n                 sha(payload[alias])==hashes[alias],\n                 'PAYLOAD_SHA_REFUSED')\n        self.backup=None\n        self.before={}\n        self.entries=None\n        self.phases=[]\n\n    def path(self,alias):\n        need(alias in ORIGINALS or alias in PAYLOAD or alias==CONFIG,\n             'UNREVIEWED_DESTINATION')\n        if alias.startswith('config/'):\n            return self.roots['config']/alias.partition('/')[2]\n        return self.roots['auto_xy']/alias\n\n    def link(self):\n        return self.roots['extras']/'auto_xy_postprint_rc16.py'\n\n    def link_target(self):\n        return str(self.roots['auto_xy']/'klipper/auto_xy_postprint_rc16.py')\n\n    def preflight(self):\n        \"\"\"All file and hash checks READ ONLY, including unknown links.\"\"\"\n        for key in ('auto_xy','config','extras'):\n            root=self.roots[key]\n            need(root.is_dir() and not root.is_symlink(),'UNTRUSTED_ROOT')\n            parent_safe(root/'_placeholder')\n        for name in ('klipper','workers','vision'):\n            d=self.roots['auto_xy']/name\n            need(d.is_dir() and not d.is_symlink(),'UNTRUSTED_SOURCE_DIR')\n        root=self.roots['backups']\n        need(not root.is_symlink() and\n             (not root.exists() or root.is_dir()),'UNTRUSTED_BACKUP_DIR')\n        originals={}\n        for alias,digest in ORIGINALS.items():\n            raw,mode=read(self.path(alias))\n            need(sha(raw)==digest,'ORIGINAL_SOURCE_HASH_MISMATCH')\n            originals[alias]=(raw,mode)\n        cfg,mode=read(self.path(CONFIG))\n        need(b'[include auto_xy_postprint_rc16.cfg]' not in cfg,\n             'CONFIG_ALREADY_INCLUDES_POSTPRINT')\n        originals[CONFIG]=(cfg,mode)\n        for alias in NEW:\n            dst=self.path(alias)\n            need(not dst.exists() and not dst.is_symlink(),\n                 'UNKNOWN_POSTPRINT_FILE')\n        need(not self.link().exists() and not self.link().is_symlink(),\n             'UNKNOWN_KLIPPER_ADDON_LINK')\n        self.before=originals\n        return {'status':'EXACT_ORIGINAL_SOURCE_PREFLIGHT',\n                'count':len(ORIGINALS),'printer_print_authorized':False}\n\n    def _private_dir(self):\n        if self.backup is None:\n            root=self.roots['backups']\n            if not root.exists():root.mkdir(mode=0o700)\n            need(root.is_dir() and not root.is_symlink(),\n                 'UNTRUSTED_BACKUP_DIR')\n            need(stat.S_IMODE(root.stat().st_mode)&0o077==0,\n                 'BACKUP_ROOT_NOT_PRIVATE')\n            folder=root/(time.strftime('%Y%m%dT%H%M%S')+'-'+\n                         secrets.token_hex(8))\n            folder.mkdir(mode=0o700)\n            fsync_parent(folder)\n            self.backup=folder\n\n    def durable_receipt(self,phase,record):\n        self._private_dir()\n        safe={k:record[k] for k in ('phase','source_state','runtime_state',\n              'reason_code','printer_print_authorized',\n              'postprint_motion_authorized')}\n        need(safe['phase']==phase and len(phase)<=64 and\n             isinstance(safe['reason_code'],str) and\n             len(safe['reason_code'])<=70 and\n             '/' not in safe['reason_code'],'UNTRUSTED_PHASE')\n        # No raw private logs, printer.cfg, saved offsets or file data.\n        next_phases=self.phases+[safe]\n        blob=json.dumps({'format':SCHEMA,'phases':next_phases},\n                        sort_keys=True,indent=2).encode()\n        atomic(self.backup/'phase_receipt.json',blob,0o600)\n        self.phases=next_phases\n\n    def backup_originals(self):\n        need(bool(self.before),'PREFLIGHT_NOT_EXECUTED')\n        self._private_dir()\n        entries={}\n        for alias in sorted(PAYLOAD|{CONFIG}):\n            exists=alias in REPLACEMENTS or alias==CONFIG\n            if exists:\n                old,mode=self.before[alias]\n                now,now_mode=read(self.path(alias))\n                need(old==now and mode==now_mode,\n                     'ORIGINAL_CHANGED_SINCE_PREFLIGHT')\n                backup='original_%02d'%len(entries)\n                atomic(self.backup/backup,old,0o600)\n                original=sha(old)\n            else:\n                dst=self.path(alias)\n                need(not dst.exists() and not dst.is_symlink(),\n                     'UNKNOWN_NEW_FILE_BEFORE_BACKUP')\n                backup=None;mode=None;original=None\n            candidate=self.new_bytes(alias)\n            entries[alias]={'existed':exists,'mode':mode,\n                            'backup':backup,'before':original,\n                            'after':sha(candidate)}\n        self.entries=entries\n        self._backup_index()\n        return {'backed_up':sum(e['existed'] for e in entries.values()),\n                'printer_print_authorized':False}\n\n    def resume_private_backup(self,receipt_path):\n        \"\"\"Read-only recovery of a source-only transactional backup.\n\n        Validate exact fixed layout, allowed aliases, candidate source\n        revision and original private backups. A killed installer cannot\n        rely on in-memory source snapshots. Never overwrite owner changes.\n        \"\"\"\n        path=Path(receipt_path)\n        root=self.roots['backups']\n        need(path.name=='phase_receipt.json' and\n             path.parent.parent==root and\n             path.parent.name not in ('.','..') and\n             not path.parent.is_symlink() and path.parent.is_dir() and\n             root.is_dir() and not root.is_symlink(),\n             'UNTRUSTED_PRIVATE_RECEIPT_PATH')\n        need(stat.S_IMODE(path.parent.stat().st_mode)&0o077==0,\n             'BACKUP_FOLDER_NOT_PRIVATE')\n        raw,_=read(path)\n        receipt=json.loads(raw.decode('utf-8'))\n        need(isinstance(receipt,dict) and\n             receipt.get('format')==SCHEMA and\n             isinstance(receipt.get('phases'),list) and\n             0<len(receipt['phases'])<=64,\n             'UNKNOWN_OR_EMPTY_PHASE_RECEIPT')\n        index_raw,_=read(path.parent/'source_receipt.json')\n        index=json.loads(index_raw.decode('utf-8'))\n        need(isinstance(index,dict) and\n             index.get('format')==SCHEMA and\n             isinstance(index.get('entries'),dict) and\n             set(index['entries'])==PAYLOAD|{CONFIG},\n             'INVALID_PRIVATE_SOURCE_INDEX')\n        items=index['entries']\n        originals={}\n        for idx,alias in enumerate(sorted(PAYLOAD|{CONFIG})):\n            item=items[alias]\n            need(isinstance(item,dict) and\n                 set(item)=={'existed','mode','backup','before','after'},\n                 'INVALID_BACKUP_INDEX_ENTRY')\n            expected_exists=alias in REPLACEMENTS or alias==CONFIG\n            need(item['existed'] is expected_exists,\n                 'UNEXPECTED_OLD_FILE_PROVENANCE')\n            if alias in PAYLOAD:\n                need(item['after']==sha(self.payload[alias]),\n                     'BACKUP_FOR_DIFFERENT_RELEASE')\n            if expected_exists:\n                need(item['backup']=='original_%02d'%idx and\n                     isinstance(item['mode'],int) and\n                     0<=item['mode']<=0o777 and\n                     isinstance(item['before'],str) and\n                     len(item['before'])==64,\n                     'INVALID_ORIGINAL_SOURCE_RECORD')\n                original,_=read(path.parent/item['backup'])\n                need(sha(original)==item['before'],\n                     'PRIVATE_BACKUP_HASH_MISMATCH')\n                if alias in ORIGINALS:\n                    need(sha(original)==ORIGINALS[alias],\n                         'UNRECOGNISED_ORIGINAL_BACKUP')\n                originals[alias]=(original,item['mode'])\n            else:\n                need(item['backup'] is None and item['mode'] is None and\n                     item['before'] is None,\n                     'UNEXPECTED_NEW_FILE_BACKUP_METADATA')\n        cfg=originals[CONFIG][0]\n        need(items[CONFIG]['after']==sha(cfg+INCLUDE) and\n             b'[include auto_xy_postprint_rc16.cfg]' not in cfg,\n             'PRINTER_CONFIG_BACKUP_CONFLICT')\n        self.backup=path.parent\n        self.before=originals\n        self.entries=items\n        self.phases=receipt['phases']\n        return {'status':'PRIVATE_ORIGINALS_VERIFIED_FOR_RECOVERY',\n                'source_restored':False,'runtime_verified':False,\n                'printer_print_authorized':False}\n\n    def _backup_index(self):\n        need(self.entries is not None,'BACKUP_NOT_READY')\n        raw=json.dumps({'format':SCHEMA,'entries':self.entries},\n                       sort_keys=True,indent=2).encode()\n        atomic(self.backup/'source_receipt.json',raw,0o600)\n        for item in self.entries.values():\n            if item['existed']:\n                b,_=read(self.backup/item['backup'])\n                need(sha(b)==item['before'],'BACKUP_HASH_MISMATCH')\n\n    def new_bytes(self,alias):\n        return (self.before[CONFIG][0]+INCLUDE if alias==CONFIG\n                else self.payload[alias])\n\n    def preapply(self):\n        \"\"\"Refuse changing original files or surprises AFTER backup.\"\"\"\n        need(self.entries is not None,'BACKUP_REQUIRED')\n        for alias,(raw,mode) in self.before.items():\n            current,current_mode=read(self.path(alias))\n            need(current==raw and current_mode==mode,\n                 'SOURCE_CHANGED_AFTER_BACKUP')\n        for alias in NEW:\n            dst=self.path(alias)\n            need(not dst.exists() and not dst.is_symlink(),\n                 'NEW_SOURCE_RACE')\n        need(not self.link().exists() and not self.link().is_symlink(),\n             'KLIPPER_LINK_RACE')\n\n    def apply_new_sources(self):\n        self.preapply()\n        # Install config include last; the original protected gate is\n        # never replaced. No printer motion/service action occurs here.\n        order=(sorted(NEW)+['workers/rc16_prepare_worker.py',\n               'klipper/auto_xy_ratos_handoff_rc16.py',CONFIG])\n        for alias in order:\n            mode=self.entries[alias]['mode'] or 0o644\n            atomic(self.path(alias),self.new_bytes(alias),mode)\n            data,_=read(self.path(alias))\n            need(sha(data)==self.entries[alias]['after'],\n                 'INSTALLED_SOURCE_HASH_MISMATCH')\n        link=self.link()\n        need(not link.exists() and not link.is_symlink(),\n             'EXTRA_LINK_APPEARED')\n        parent_safe(link)\n        link.symlink_to(self.link_target())\n        fsync_parent(link)\n        self.verify_new_sources()\n\n    def verify_new_sources(self):\n        need(self.entries is not None,'BACKUP_REQUIRED')\n        for alias,item in self.entries.items():\n            data,mode=read(self.path(alias))\n            need(sha(data)==item['after'] and\n                 mode==(item['mode'] or 0o644),\n                 'NEW_SOURCE_MISMATCH')\n        need(self.link().is_symlink() and\n             os.readlink(self.link())==self.link_target(),\n             'KLIPPER_EXTRA_LINK_MISMATCH')\n\n    def _prevalidate_restore(self):\n        \"\"\"Preflight EVERY restore target before ANY restoration write.\"\"\"\n        self._backup_index()\n        for alias,item in self.entries.items():\n            dst=self.path(alias)\n            if not dst.exists():\n                need(not dst.is_symlink() and not item['existed'],\n                     'ORIGINAL_MISSING_BEFORE_ROLLBACK')\n                continue\n            data,_=read(dst)\n            need(sha(data) in\n                 ([item['after'],item['before']]\n                  if item['existed'] else [item['after']]),\n                 'OWNER_EDIT_OR_UNKNOWN_FILE_REFUSE_ROLLBACK')\n        link=self.link()\n        # A dangling symlink returns exists() == False! It must not be\n        # silently treated as an absent link and then unlinked, because an\n        # operator may have added a different symlink while installing.\n        need((not link.exists() and not link.is_symlink()) or (\n            link.is_symlink() and os.readlink(link)==self.link_target()),\n            'UNKNOWN_LINK_REFUSE_ROLLBACK')\n\n    def restore_sources(self):\n        need(self.entries is not None,'BACKUP_REQUIRED')\n        self._prevalidate_restore()\n        link=self.link()\n        if link.is_symlink():\n            link.unlink();fsync_parent(link)\n        order=[CONFIG,'klipper/auto_xy_ratos_handoff_rc16.py',\n               'workers/rc16_prepare_worker.py']+sorted(NEW,reverse=True)\n        for alias in order:\n            item=self.entries[alias]\n            dst=self.path(alias)\n            if item['existed']:\n                previous,_=read(self.backup/item['backup'])\n                need(sha(previous)==item['before'],\n                     'PRIVATE_ORIGINAL_BACKUP_CHANGED')\n                current,current_mode=read(dst)\n                # A byte-identical original with the wrong filesystem mode\n                # still needs exact restoration; never report recovered\n                # ownership/permissions from a digest check alone.\n                if (sha(current)!=item['before'] or\n                        current_mode!=item['mode']):\n                    atomic(dst,previous,item['mode'])\n            elif dst.exists():\n                data,_=read(dst)\n                need(sha(data)==item['after'],\n                     'SOURCE_CHANGED_DURING_RESTORE')\n                dst.unlink();fsync_parent(dst)\n        self.verify_original_sources()\n\n    def verify_original_sources(self):\n        need(self.entries is not None,'BACKUP_REQUIRED')\n        for alias,item in self.entries.items():\n            dst=self.path(alias)\n            if item['existed']:\n                data,mode=read(dst)\n                need(sha(data)==item['before'] and mode==item['mode'],\n                     'EXACT_ORIGINAL_NOT_RESTORED')\n            else:\n                need(not dst.exists() and not dst.is_symlink(),\n                     'EXPERIMENTAL_FILE_REMAINS')\n        need(not self.link().exists() and not self.link().is_symlink(),\n             'EXPERIMENTAL_LINK_REMAINS')\n        for alias,digest in ORIGINALS.items():\n            data,_=read(self.path(alias))\n            need(sha(data)==digest,'PROTECTED_SOURCE_ORIGINAL_MISMATCH')\n        return {'source_state':'ORIGINAL_HASHES_VERIFIED',\n                'runtime_state':'NOT_CHECKED',\n                'printer_print_authorized':False}\n",
  "auto_xy_postprint_pinned_sources_rc16": "\"\"\"RC16 immutable source-manifest acceptance for source-only installer staging.\n\nThis is a PURE buffer validator: no URL fetch, service restart, file write,\nG-code, nozzle movement or printer access. A future frontend must retrieve\nbytes from EXACT immutable GitHub paths and pass them here. Hash the Git\nblob envelope as well as the exact approved path map. No mutable branch,\nunpinned filename or local user-supplied SHA set is accepted.\n\nThis staged revision contains only the 10 modules/config from the merged\noffline-reviewed PR47; do not conflate that source candidate with a\nprinter-verified release or a complete installable CLI.\n\"\"\"\nimport hashlib\n\nSOURCE_REV='d6dad9f5858a8aa5e8b09a95ffbf5079a670621b'\nSOURCE_REPO='peteoak/ratos-vaoc-auto-xy'\n# Immutable source path => (reviewed on-Pi relative destination, Git blob SHA1)\nSOURCES={\n    'src/auto_xy_ratos_handoff_rc16_postprint.py':(\n        'klipper/auto_xy_ratos_handoff_rc16.py',\n        'd073b459a14388629894437516516c408052b640'),\n    'src/tools/rc16_prepare_worker_postprint.py':(\n        'workers/rc16_prepare_worker.py',\n        'f6aaa1d0ac57fe0c9f6cbea9c32612d822fc73bb'),\n    'src/tools/rc16_postprint_terminal_lab.py':(\n        'workers/rc16_postprint_terminal_lab.py',\n        '1f0b36319d5dea4695f4b1789f481b1363bee6a8'),\n    'src/auto_xy_postprint_rc16.py':(\n        'klipper/auto_xy_postprint_rc16.py',\n        '5d53d135e5e08ae70100f2b23ec03c51876de675'),\n    'src/auto_xy_postprint_rc16_supervised.py':(\n        'klipper/auto_xy_postprint_rc16_supervised.py',\n        'd4cc9eba28c8102618726eeeaf4ebef23c980bdc'),\n    'src/auto_xy_postprint_end_origin_rc16_lab.py':(\n        'klipper/auto_xy_postprint_end_origin_rc16_lab.py',\n        '6406f9591d85ece5a35d0c2ba69ae74535e97084'),\n    'src/auto_xy_postprint_cancel_interceptor_rc16_lab.py':(\n        'klipper/auto_xy_postprint_cancel_interceptor_rc16_lab.py',\n        'cc2d778baa15a820e03063d80d80b7f628d83216'),\n    'src/auto_xy_postprint_measure_rc16_lab.py':(\n        'klipper/auto_xy_postprint_measure_rc16_lab.py',\n        'dca6cceda8edd9738af53bb4c668c416d4eb2bca'),\n    'src/auto_xy_postprint_supervised_rc16_lab.py':(\n        'klipper/auto_xy_postprint_supervised_rc16_lab.py',\n        'bb01891fe78e4784225455b5874d597926d5737f'),\n    'config/auto_xy_postprint_rc16.cfg':(\n        'config/auto_xy_postprint_rc16.cfg',\n        'c3ec4681025933e4696c77db4e0d097538142916'),\n}\nMAX_BYTES=3*1024*1024\n\n\nclass SourcePinRefused(ValueError):\n    pass\n\n\ndef _git_blob(data):\n    return hashlib.sha1(b'blob '+str(len(data)).encode('ascii')+\n                        b'\\0'+data).hexdigest()\n\n\ndef validate_snapshot(raw_source_files):\n    \"\"\"Accept only 10 exact path-keyed buffers, return dest/SHA256 maps.\n\n    These dictionaries may be used with the PR47 file adapter but MUST\n    not serve as authorization to write files or invoke a restart.\n    \"\"\"\n    if (not isinstance(raw_source_files,dict) or\n            set(raw_source_files)!=set(SOURCES)):\n        raise SourcePinRefused('UNREVIEWED_SOURCE_PATH_SET')\n    payload={}\n    digests={}\n    for path,(dest,expected_blob) in SOURCES.items():\n        raw=raw_source_files[path]\n        if (not isinstance(raw,bytes) or len(raw)>MAX_BYTES or\n                _git_blob(raw)!=expected_blob):\n            raise SourcePinRefused('PINNED_SOURCE_BLOB_MISMATCH')\n        if dest in payload:\n            raise SourcePinRefused('DUPLICATE_INSTALL_DESTINATION')\n        payload[dest]=raw\n        digests[dest]=hashlib.sha256(raw).hexdigest()\n    return payload,digests\n\n\ndef immutable_source_urls():\n    \"\"\"Return source URIs only, never fetch or execute downloaded content.\"\"\"\n    return {\n        path:'https://raw.githubusercontent.com/'+SOURCE_REPO+\n             '/'+SOURCE_REV+'/'+path\n        for path in SOURCES\n    }\n",
  "auto_xy_postprint_release_gate_rc16": "\"\"\"RC16 postprint source-only runtime acceptance gates (Python 3.9).\n\nThe old PR40 installer failed on the user's RatOS Pi. No source changes\nare authorized by this module. It is a PURE validator of mock/injected\nMoonraker read-only snapshots, not a CLI, printer command, nor permission\nto print or move. The authoritative printer remains original RC16 with\n13/13 owner-verified protections, and postprint beta is NOT installed.\n\nUnknown, missing, in-progress, stopped, stale or inconsistent state\nfails closed. It deliberately distinguishes a safe TO ATTEMPT a\nsource-upgrade from a successful source/runtime-ready upgrade, which\nmust be established only after actual service restart.\n\"\"\"\nfrom collections.abc import Mapping\n\nALLOWED_IDLE=frozenset(('standby','complete','cancelled','error'))\nREQUIRED_BASE_SECTIONS=frozenset((\n    'auto_xy_gate','auto_xy_ratos_handoff_rc16','gcode_macro END_PRINT',\n))\nPOSTPRINT_SECTION='auto_xy_postprint_rc16'\n\n\nclass ReleaseGateRefused(ValueError):\n    def __init__(self,code):\n        self.code=code\n        super().__init__(code)\n\n\ndef need(value,code):\n    if not value:raise ReleaseGateRefused(code)\n\n\ndef _map(value,code):\n    need(isinstance(value,Mapping),code)\n    return value\n\n\ndef _true(dictionary,key):\n    return dictionary.get(key) is True\n\n\ndef _false(dictionary,key):\n    return dictionary.get(key) is False\n\n\ndef _base(runtime,printer):\n    runtime=_map(runtime,'RUNTIME_SNAPSHOT_MISSING')\n    printer=_map(printer,'PRINTER_INFO_MISSING')\n    need(printer.get('state')=='ready','KLIPPER_NOT_READY')\n    config=_map(_map(runtime.get('configfile'),\n                     'CONFIGFILE_STATUS_MISSING').get('config'),\n                'ACTIVE_CONFIG_NOT_AVAILABLE')\n    need(REQUIRED_BASE_SECTIONS.issubset(config),\n         'ORIGINAL_GATE_OR_NATIVE_END_PRINT_NOT_LOADED')\n    printstats=_map(runtime.get('print_stats'),'PRINT_STATE_MISSING')\n    sd=_map(runtime.get('virtual_sdcard'),'VIRTUAL_SD_STATUS_MISSING')\n    vaoc=_map(runtime.get('gcode_macro _VAOC'),\n              'NATIVE_VAOC_STATUS_MISSING')\n    h=_map(runtime.get('auto_xy_ratos_handoff_rc16'),\n           'PROTECTED_HANDOFF_NOT_LOADED')\n    stored=_map(_map(runtime.get('save_variables'),\n                     'SAVED_VARIABLES_STATUS_MISSING').get('variables'),\n                'SAVED_VARIABLES_NOT_AVAILABLE')\n    need(printstats.get('state') in ALLOWED_IDLE,\n         'PRINTER_PRINT_OR_PAUSE_ACTIVE')\n    need(_false(sd,'is_active'),'VIRTUAL_SD_ACTIVITY_UNKNOWN_OR_ACTIVE')\n    need(_false(vaoc,'is_started'),'NATIVE_VAOC_ACTIVE_OR_UNKNOWN')\n    need(all(_true(h,key) for key in (\n        'enabled','armed','sd_api_guarded','resume_api_guarded')),\n        'RC16_PROTECTED_HANDOFF_NOT_FULLY_ARMED')\n    need(_false(h,'busy'),'PROTECTED_HANDOFF_BUSY_OR_UNKNOWN')\n    # Markers MUST be explicit absent/False/zero. No truthy\n    # persisted fault or in-progress marker is accepted.\n    for key in ('auto_xy_v2_fault','auto_xy_v2_in_progress'):\n        need(stored.get(key) in (None,False,0,'0'),\n             'UNRESOLVED_SAVED_AUTOXY_FAULT_OR_PROGRESS')\n    return runtime,config\n\n\ndef preinstall(runtime,printer):\n    \"\"\"Qualify existing ORIGINAL, protected idle printer, default no addon.\n\n    This is a read-only prerequisite and does not guarantee a later\n    restart, source integrity, software installation, or printer movement.\n    \"\"\"\n    runtime,config=_base(runtime,printer)\n    need(POSTPRINT_SECTION not in config and\n         POSTPRINT_SECTION not in runtime,\n         'POSTPRINT_ALREADY_LOADED_OR_PARTIALLY_PRESENT')\n    need('gcode_macro AUTO_XY_POSTPRINT_NEXT_ON' not in config,\n         'POSTPRINT_OPTIONAL_MACROS_ALREADY_LOADED')\n    return {\n        'gate':'ORIGINAL_RC16_IDLE_READY',\n        'postprint_installed':False,\n        'safe_to_attempt_source_upgrade':True,\n        'printer_print_authorized':False,\n        'postprint_motion_authorized':False,\n    }\n\n\ndef after_install(runtime,printer):\n    \"\"\"Demand complete actual activation, not only Klipper 'ready'.\n\n    Requires acknowledged original SD/resume protections, exact\n    postprint native hook installation, cancel guard, and one-shot\n    NEXT/active session default OFF. Never infers printer movement or\n    print completion from this status.\n    \"\"\"\n    runtime,config=_base(runtime,printer)\n    need(POSTPRINT_SECTION in config,\n         'POSTPRINT_CONFIG_EXTENSION_NOT_LOADED')\n    need('gcode_macro AUTO_XY_POSTPRINT_NEXT_ON' in config\n         and 'gcode_macro AUTO_XY_POSTPRINT_NEXT_OFF' in config\n         and 'gcode_macro AUTO_XY_POSTPRINT_STATUS' in config,\n         'POSTPRINT_OPERATOR_MACROS_NOT_LOADED')\n    post=_map(runtime.get(POSTPRINT_SECTION),\n              'POSTPRINT_STATUS_OBJECT_MISSING')\n    need(_true(post,'enabled'),'POSTPRINT_EXTENSION_DISABLED_OR_MISSING')\n    need(_true(post,'hook_installed'),'POSTPRINT_HOOK_NOT_INSTALLED')\n    need(post.get('ready_phase')=='HANDLERS_ARMED',\n         'POSTPRINT_KLIPPER_READY_ORDER_NOT_CONFIRMED')\n    need(_true(post,'cancel_entry_guard_healthy'),\n         'NATIVE_CANCEL_ENTRY_GUARD_NOT_HEALTHY')\n    need(_false(post,'next_print_armed'),\n         'POSTPRINT_NEXT_PRINT_UNEXPECTEDLY_ARMED')\n    need(_false(post,'active_postprint_session'),\n         'POSTPRINT_SESSION_ACTIVE_OR_UNKNOWN')\n    need(_false(post,'owner_mechanical_clearance_ack'),\n         'POSTPRINT_OWNER_ACK_NOT_DISARMED')\n    return {\n        'gate':'POSTPRINT_RUNTIME_GUARDS_VERIFIED',\n        'active_original_print_protection':True,\n        'next_print_armed':False,\n        'owner_trial_required':True,\n        'printer_print_authorized':False,\n        'postprint_motion_authorized':False,\n    }\n\n\ndef original_restored(runtime,printer):\n    \"\"\"Check active original runtime after separately SHA-proven restore.\n\n    Proves only state at the moment of the read-only query, not that\n    source files were backed up/restored correctly.\n    \"\"\"\n    result=preinstall(runtime,printer)\n    return dict(result,gate='ORIGINAL_RUNTIME_READY_AFTER_RESTORE',\n                source_restoration_verified_here=False)\n",
  "auto_xy_postprint_release_coordinator_rc16": "\"\"\"Source-only composition of PR45 + PR47 + verified Moonraker gates.\n\nThis is NOT a live installer or release. Service operations, Moonraker\nsnapshots and permission checks are ONLY injected callbacks. The module\nitself cannot contact a printer, run sudo/systemctl, fetch code, move a\nhead, change offsets or send G-code.\n\nA real deployment requires additional protections, including exclusive\nmaintenance/print-start lock around all source mutations: an idle status\nsnapshot alone cannot prevent a race with a newly started print.\n\"\"\"\nfrom auto_xy_postprint_install_transaction_rc16 import orchestrate\nfrom auto_xy_postprint_file_adapter_rc16 import SourceTransaction\nfrom auto_xy_postprint_pinned_sources_rc16 import validate_snapshot\nfrom auto_xy_postprint_release_gate_rc16 import (\n    preinstall, after_install, original_restored)\n\n\nclass CandidateOrchestrator:\n    \"\"\"Offline acceptance composition; no import-time side effects.\n\n    status_snapshot() returns tuple (Moonraker status map, printer info\n    result). permission_check() makes no changes. restart_action()\n    is supplied by a fake service during offline tests ONLY.\n    \"\"\"\n    def __init__(self,*,roots,raw_source_files,\n                 status_snapshot,permission_check,restart_action):\n        buffers,sha256=validate_snapshot(raw_source_files)\n        self.file=SourceTransaction(roots,buffers,sha256)\n        self.status_snapshot=status_snapshot\n        self.permission_check=permission_check\n        self.restart_action=restart_action\n        self.last_preflight=None\n        self.last_active=None\n\n    def preflight(self):\n        \"\"\"Read-only complete startup and original source check.\"\"\"\n        runtime,info=self.status_snapshot()\n        state=preinstall(runtime,info)\n        checked=self.file.preflight()\n        # A policy callback returning False/None/unknown is not proof of\n        # permission to restart. Do not accept a merely nonthrowing query.\n        if self.permission_check() is not True:\n            raise RuntimeError('SERVICE_RESTART_CAPABILITY_NOT_PROVEN')\n        self.last_preflight={'runtime':state['gate'],\n                             'source':checked['status'],\n                             'source_count':checked['count'],\n                             'printer_print_authorized':False,\n                             'postprint_motion_authorized':False}\n        return dict(self.last_preflight)\n\n    def _assert_original_before_write(self):\n        # A stale earlier idle snapshot cannot justify a file replacement.\n        # Nevertheless a production runtime lock is still outstanding.\n        runtime,info=self.status_snapshot()\n        preinstall(runtime,info)\n\n    def _apply(self):\n        # The read-only second idle check is executed by the pure\n        # transaction's before_apply callback OUTSIDE its rollback/restart\n        # recovery branch. Never restart Klipper on a busy-printer refusal.\n        self.file.apply_new_sources()\n\n    def _verify_new_runtime(self):\n        self.file.verify_new_sources()\n        runtime,info=self.status_snapshot()\n        self.last_active=after_install(runtime,info)\n\n    def _verify_original_runtime(self):\n        self.file.verify_original_sources()\n        runtime,info=self.status_snapshot()\n        self.last_active=original_restored(runtime,info)\n\n    def execute_offline_with_injected_service(self):\n        \"\"\"Drive transactions only where all callbacks are injected.\n\n        Do NOT wire this function to a printer CLI before an exclusive\n        maintenance/print lock + service lifecycle adapter is completed.\n        \"\"\"\n        return orchestrate(\n            prove_idle_and_restart_capability=self.preflight,\n            backup_originals=self.file.backup_originals,\n            apply_new_sources=self._apply,\n            restart_klipper=self.restart_action,\n            verify_new_runtime=self._verify_new_runtime,\n            restore_sources=self.file.restore_sources,\n            verify_original_sources=self.file.verify_original_sources,\n            verify_original_runtime=self._verify_original_runtime,\n            durable_receipt=self.file.durable_receipt,\n            before_apply=self._assert_original_before_write)\n",
  "auto_xy_postprint_service_generation_rc16": "\"\"\"RC16 supervised postprint: independently prove Klipper service generation.\n\nPure Python 3.9, no subprocesses, no filesystem writes, no printer APIs.\nModels standard systemd show properties before and after the\nOWNER-controlled, explicit service restart action. This is not a guarantee\nthat the printed object's travel clearance is safe; that is a separate\nowner-supervised hardware step.\n\nA successful sudo/systemctl exit status or a currently running old service\nis NOT proof of a new generation. Require an observable changed invocation\nID (preferred) or MainPID (conservative fallback) AND active running\nservice, then permit the separate strict Klipper loaded-runtime verification.\n\"\"\"\nimport re\n\nINVOCATION=re.compile(r'^[0-9a-fA-F]{32}$')\n\n\nclass GenerationRefused(ValueError):\n    pass\n\n\ndef snapshot(service):\n    \"\"\"Parse only allowlisted, harmless machine-generated unit properties.\"\"\"\n    if not isinstance(service,dict):\n        raise GenerationRefused('KLIPPER_RESTART_SERVICE_STATUS_MISSING')\n    pid=service.get('MainPID')\n    if not isinstance(pid,(str,int)) or not str(pid).isdigit():\n        raise GenerationRefused('KLIPPER_RESTART_MAINPID_UNKNOWN')\n    pid=int(pid)\n    if pid<0 or pid>2**31-1:\n        raise GenerationRefused('KLIPPER_RESTART_MAINPID_INVALID')\n    invocation=service.get('InvocationID','')\n    if not isinstance(invocation,str):\n        raise GenerationRefused('KLIPPER_RESTART_INVOCATIONID_INVALID')\n    invocation=(invocation.lower()\n                if INVOCATION.fullmatch(invocation) and\n                   invocation.lower()!='0'*32 else '')\n    return {\n        'pid':pid,\n        'invocation':invocation,\n        'active':service.get('ActiveState')=='active',\n        'running':service.get('SubState')=='running',\n    }\n\n\ndef baseline(before):\n    old=snapshot(before)\n    if not old['active'] or not old['running'] or old['pid']==0:\n        raise GenerationRefused('KLIPPER_RESTART_BASELINE_NOT_RUNNING')\n    return old\n\n\ndef new_generation(old,candidate):\n    \"\"\"Accept only a different, actively running unit generation.\"\"\"\n    now=snapshot(candidate)\n    if not (now['active'] and now['running'] and now['pid']>0):\n        return False\n    # A nonempty InvocationID on both sides is stronger than PID alone,\n    # which can be reused across sessions. Do not accept a changed PID\n    # when systemd explicitly says it is the SAME unit invocation.\n    if old['invocation'] and now['invocation']:\n        return old['invocation']!=now['invocation']\n    return old['pid']!=now['pid']\n\n\ndef stable_new_generation(old,first,second):\n    \"\"\"Two stable consecutive polls guard against transient service states.\"\"\"\n    if not new_generation(old,first) or not new_generation(old,second):\n        return False\n    a=snapshot(first)\n    b=snapshot(second)\n    return (a['pid']==b['pid'] and\n            a['invocation']==b['invocation'])\n\n\ndef restart_class(exc=None,returncode=None):\n    \"\"\"Map only safe error kinds; never accept subprocess output as a code.\"\"\"\n    if returncode is not None:\n        if isinstance(returncode,int) and 0<returncode<256:\n            return 'KLIPPER_RESTART_NONZERO_EXIT_'+str(returncode)\n        return 'KLIPPER_RESTART_SUBPROCESS_FAILURE'\n    name=type(exc).__name__ if exc is not None else ''\n    if name=='TimeoutExpired':\n        return 'KLIPPER_RESTART_TIMEOUT'\n    if name in ('OSError','FileNotFoundError','PermissionError'):\n        return 'KLIPPER_RESTART_OSERROR'\n    return 'KLIPPER_RESTART_SUBPROCESS_FAILURE'\n"
}

ROOTS={
    'auto_xy':Path('/home/pi/auto_xy'),
    'config':Path('/home/pi/printer_data/config'),
    'extras':Path('/home/pi/klipper/klippy/extras'),
    'backups':Path('/home/pi/AutoXY_Postprint_RC16_Backups'),
}
MOONRAKER='http://127.0.0.1:7125'
MAX_RESPONSE=4*1024*1024
READY_TIMEOUT=85
SERVICE_TIMEOUT=45
SERVICE_GENERATION_TIMEOUT=90
_RESTART_HISTORY=[]
STATUS_OBJECTS=(
    'configfile','print_stats','virtual_sdcard','gcode_macro _VAOC',
    'auto_xy_ratos_handoff_rc16','save_variables',
)
LOAD_ORDER=(
    'auto_xy_postprint_install_transaction_rc16',
    'auto_xy_postprint_file_adapter_rc16',
    'auto_xy_postprint_pinned_sources_rc16',
    'auto_xy_postprint_release_gate_rc16',
    'auto_xy_postprint_release_coordinator_rc16',
    'auto_xy_postprint_service_generation_rc16',
)


class InstallerRefused(RuntimeError):
    pass


def refuse(condition,code):
    if not condition:
        raise InstallerRefused(code)


def git_blob(data):
    return hashlib.sha1(
        b'blob '+str(len(data)).encode('ascii')+b'\0'+data).hexdigest()


def install_bundled_libraries():
    """Verify and load source-code libraries; does not use the network."""
    modules={}
    for name in LOAD_ORDER:
        raw=BUNDLED_SOURCES[name].encode('utf-8')
        refuse(git_blob(raw)==BUNDLED_HASHES[name],
               'BUNDLED_LIBRARY_INTEGRITY_REFUSED')
        mod=types.ModuleType(name)
        mod.__file__='<immutable_reviewed_source:'+name+'>'
        sys.modules[name]=mod
        exec(compile(raw,mod.__file__,'exec'),mod.__dict__)
        modules[name]=mod
    return modules


def _get(url,maxbytes=MAX_RESPONSE,timeout=12):
    with urlopen(url,timeout=timeout) as response:
        data=response.read(maxbytes+1)
    refuse(len(data)<=maxbytes,'REMOTE_RESPONSE_TOO_LARGE')
    return data


def _snapshot():
    """Read-only Moonraker GET; do NOT expose potentially private objects."""
    info=json.loads(_get(MOONRAKER+'/printer/info'))['result']
    qs='&'.join(quote(x,safe='') for x in STATUS_OBJECTS)
    reply=json.loads(_get(MOONRAKER+'/printer/objects/query?'+qs))
    refuse(isinstance(reply.get('result'),dict) and
           isinstance(reply['result'].get('status'),dict),
           'MOONRAKER_STATUS_MISSING')
    state=reply['result']['status']
    # The new addon object is NOT present on the original owner's
    # restored printer. Moonraker can refuse queries for unknown objects.
    # Only query it when the *loaded* Klipper config declares that section.
    config=state.get('configfile',{}).get('config',{})
    if isinstance(config,dict) and 'auto_xy_postprint_rc16' in config:
        addon=json.loads(_get(
            MOONRAKER+'/printer/objects/query?auto_xy_postprint_rc16'))
        extra=addon.get('result',{}).get('status',{})
        refuse(isinstance(extra,dict) and
               'auto_xy_postprint_rc16' in extra,
               'POSTPRINT_OBJECT_DECLARED_BUT_NOT_QUERYABLE')
        state.update(extra)
    return state,info


def _service_executable():
    path=shutil.which('systemctl')
    sudo=shutil.which('sudo')
    refuse(bool(path) and bool(sudo),
           'REQUIRED_SYSTEMCTL_OR_SUDO_MISSING')
    return sudo,path


def _service_permission():
    sudo,ctl=_service_executable()
    try:
        p=subprocess.run([sudo,'-n','-l',ctl,'restart','klipper'],
            stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,check=False,timeout=8)
        return p.returncode==0
    except (OSError,subprocess.TimeoutExpired):
        return False


def _service_info():
    """READ ONLY: limited public systemd properties; no private logs."""
    ctl=shutil.which('systemctl')
    refuse(bool(ctl),'KLIPPER_RESTART_SERVICE_QUERY_UNAVAILABLE')
    try:
        p=subprocess.run(
            [ctl,'show','klipper.service','--no-pager',
             '--property=MainPID,InvocationID,ActiveState,SubState'],
            stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,check=False,timeout=8)
    except (OSError,subprocess.TimeoutExpired):
        raise InstallerRefused('KLIPPER_RESTART_SERVICE_QUERY_UNAVAILABLE')
    refuse(p.returncode==0 and len(p.stdout)<=4096,
           'KLIPPER_RESTART_SERVICE_QUERY_UNAVAILABLE')
    permitted={'MainPID','InvocationID','ActiveState','SubState'}
    props={}
    for line in p.stdout.decode('utf-8','replace').splitlines():
        name,sep,value=line.partition('=')
        if name in permitted and sep:
            refuse(name not in props and len(value)<90,
                   'KLIPPER_RESTART_SERVICE_QUERY_UNAVAILABLE')
            props[name]=value
    refuse({'MainPID','ActiveState','SubState'}.issubset(props),
           'KLIPPER_RESTART_SERVICE_QUERY_UNAVAILABLE')
    return props


def _service_baseline():
    generation=sys.modules['auto_xy_postprint_service_generation_rc16']
    try:
        return generation.baseline(_service_info())
    except generation.GenerationRefused:
        raise InstallerRefused('KLIPPER_RESTART_BASELINE_NOT_RUNNING')


def _restart():
    """Request the EXACT previously policy-approved restart command.

    A sudo command exit code and a later 'active' service are insufficient
    individually. A new, stable systemd invocation (or new MainPID where
    InvocationID is unavailable) is independently required; afterwards
    the separate original/new Klipper loaded-runtime gates must pass.

    A systemctl timeout/nonzero can still mean that the service actually
    recovered later. Reconcile only when the new generation has been
    observed twice; otherwise fail with a privacy-safe reason code.
    """
    generation=sys.modules['auto_xy_postprint_service_generation_rc16']
    before=_service_baseline()
    sudo,ctl=_service_executable()
    error_code=None
    try:
        p=subprocess.run(
            [sudo,'-n',ctl,'restart','klipper'],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
            check=False,timeout=SERVICE_TIMEOUT)
        if p.returncode!=0:
            error_code=generation.restart_class(returncode=p.returncode)
    except (OSError,subprocess.TimeoutExpired) as exc:
        error_code=generation.restart_class(exc)
    attempt=len(_RESTART_HISTORY)+1
    first=None
    deadline=time.monotonic()+SERVICE_GENERATION_TIMEOUT
    while time.monotonic()<deadline:
        try:
            props=_service_info()
            if generation.new_generation(before,props):
                if (first is not None and
                        generation.stable_new_generation(before,first,props)):
                    _RESTART_HISTORY.append({
                        'attempt':attempt,
                        'service_generation_verified':True,
                        'command_status':error_code or 'RETURNED_ZERO',
                        'reconciled':error_code is not None,
                    })
                    return
                first=props
            else:
                first=None
        except (InstallerRefused,generation.GenerationRefused):
            first=None
        time.sleep(1)
    code=error_code or 'KLIPPER_RESTART_NO_NEW_SERVICE_GENERATION'
    _RESTART_HISTORY.append({
        'attempt':attempt,
        'service_generation_verified':False,
        'command_status':code,
        'reconciled':False,
    })
    raise InstallerRefused(code)

def _wait_runtime(predicate):
    """Wait a bounded time for Klipper to reach the expected loaded state."""
    limit=time.monotonic()+READY_TIMEOUT
    last_type='UNAVAILABLE'
    while time.monotonic()<limit:
        try:
            state,info=_snapshot()
            if predicate(state,info):
                return state,info
            last_type='REQUIRED_RUNTIME_GUARDS_NOT_LOADED'
        except (OSError,KeyError,ValueError,InstallerRefused) as exc:
            last_type=type(exc).__name__
        time.sleep(1)
    raise InstallerRefused('RUNTIME_READY_TIMEOUT_'+last_type)


def _wait_new_runtime():
    gate=sys.modules['auto_xy_postprint_release_gate_rc16']
    return _wait_runtime(lambda state,info:
                         _probe(gate.after_install,state,info))


def _wait_original_runtime():
    gate=sys.modules['auto_xy_postprint_release_gate_rc16']
    return _wait_runtime(lambda state,info:
                         _probe(gate.original_restored,state,info))


def _probe(fn,state,info):
    try:
        fn(state,info)
        return True
    except Exception:
        return False


def _fetch_candidate():
    """Read ten exact immutable candidate file buffers, no file writes."""
    pins=sys.modules['auto_xy_postprint_pinned_sources_rc16']
    paths=pins.immutable_source_urls()
    raw={name:_get(url,pins.MAX_BYTES) for name,url in paths.items()}
    # Verifies the reviewed Git blob and refuses any new/unknown file.
    pins.validate_snapshot(raw)
    return raw


def _save_private_payload(agent):
    """Persist verified candidate sources before any install source writes."""
    fs=sys.modules['auto_xy_postprint_file_adapter_rc16']
    pins=sys.modules['auto_xy_postprint_pinned_sources_rc16']
    root=agent.file.backup
    refuse(root is not None and root.is_dir(),
           'VERIFIED_BACKUP_NOT_AVAILABLE_FOR_PAYLOAD')
    # Exact order is stable across crash-and-new-process rollback.
    for index,name in enumerate(sorted(pins.SOURCES)):
        destination=pins.SOURCES[name][0]
        data=agent.file.payload[destination]
        fs.atomic(root/('candidate_%02d'%index),data,0o600)
        readback,_=fs.read(root/('candidate_%02d'%index))
        refuse(readback==data,'PRIVATE_CANDIDATE_COPY_MISMATCH')


def _load_private_candidate(receipt):
    """Use only locally hash-pinned, private source bytes for offline restore."""
    fs=sys.modules['auto_xy_postprint_file_adapter_rc16']
    pins=sys.modules['auto_xy_postprint_pinned_sources_rc16']
    path=Path(receipt)
    refuse(path.name=='phase_receipt.json' and
           path.parent.parent==ROOTS['backups'] and
           path.parent.is_dir() and not path.parent.is_symlink() and
           not ROOTS['backups'].is_symlink(),
           'UNTRUSTED_RECOVERY_RECEIPT_PATH')
    result={}
    for index,name in enumerate(sorted(pins.SOURCES)):
        raw,_=fs.read(path.parent/('candidate_%02d'%index))
        result[name]=raw
    pins.validate_snapshot(result)
    return result


def _build_coordinator(raw, snapshot=None, permission=None, restart=None):
    mod=sys.modules['auto_xy_postprint_release_coordinator_rc16']
    return mod.CandidateOrchestrator(
        roots=ROOTS,raw_source_files=raw,
        status_snapshot=snapshot or _snapshot,
        permission_check=permission or _service_permission,
        restart_action=restart or _restart)


def _installer_agent(raw):
    agent=_build_coordinator(raw)
    old_backup=agent.file.backup_originals
    def backed_up():
        old_backup()
        _save_private_payload(agent)
    agent.file.backup_originals=backed_up
    old_new=agent._verify_new_runtime
    old_original=agent._verify_original_runtime
    def new_runtime():
        agent.file.verify_new_sources()
        _wait_new_runtime()
        return old_new()
    def original_runtime():
        agent.file.verify_original_sources()
        _wait_original_runtime()
        return old_original()
    agent._verify_new_runtime=new_runtime
    agent._verify_original_runtime=original_runtime
    return agent


def _readonly_status():
    gate=sys.modules['auto_xy_postprint_release_gate_rc16']
    status,info=_snapshot()
    for phase,check in (
        ('POSTPRINT_RUNTIME_GUARDS_VERIFIED',gate.after_install),
        ('ORIGINAL_RC16_IDLE_READY',gate.preinstall)):
        try:
            accepted=check(status,info)
            return {'status':phase,
                    'postprint_installed':
                        phase=='POSTPRINT_RUNTIME_GUARDS_VERIFIED',
                    'printer_print_authorized':False,
                    'postprint_motion_authorized':False}
        except Exception:
            pass
    return {'status':'RUNTIME_NOT_VERIFIED',
            'postprint_installed':'UNKNOWN',
            'printer_print_authorized':False,
            'postprint_motion_authorized':False}


def _check():
    raw=_fetch_candidate()
    agent=_build_coordinator(raw)
    out=agent.preflight()
    _service_baseline()  # read-only; must be able to prove restart generation
    return {'status':'READY_FOR_OPERATOR_SUPERVISED_INSTALL',
            'prerequisites':out,
            'changes_made':False}


def _install():
    _RESTART_HISTORY.clear()
    raw=_fetch_candidate()
    agent=_installer_agent(raw)
    try:
        outcome=agent.execute_offline_with_injected_service()
        return {'status':outcome['phase'],
                'receipt':str(agent.file.backup/'phase_receipt.json'),
                'restart_proof':list(_RESTART_HISTORY),
                'postprint_next_print_armed':False,
                'owner_supervised_physical_test_pending':True,
                'printer_print_authorized':False}
    except Exception as exc:
        result={'status':'INSTALL_NOT_VERIFIED',
                'exception_type':type(exc).__name__,
                'restart_proof':list(_RESTART_HISTORY),
                'receipt':str(agent.file.backup/'phase_receipt.json')
                    if agent.file.backup else None}
        refusal=getattr(exc,'result',None)
        if isinstance(refusal,dict):
            result.update({key:refusal.get(key) for key in (
                'phase','source_state','runtime_state','reason_code')})
        raise InstallationFailure(result) from exc


class InstallationFailure(Exception):
    def __init__(self,result):
        self.result=result
        super().__init__(result['status'])


def _confirmed_idle_even_if_addon_did_not_load(runtime,info):
    """Read-only minimal motion/print checks for explicit manual recovery.

    A failed new Klipper addon may leave the service ready but its
    protected handoff/cancellation hooks missing. That is exactly
    when the owner may need to recover from private backups. Do not
    require the broken addon to validate itself, but NEVER accept an
    actually active print, virtual SD job or native VAOC operation.
    A true result does not replace the owner's no-new-prints promise.
    """
    if not isinstance(info,dict) or info.get('state')!='ready':
        return False
    try:
        ps=runtime['print_stats']
        sd=runtime['virtual_sdcard']
        vaoc=runtime['gcode_macro _VAOC']
        handoff=runtime.get('auto_xy_ratos_handoff_rc16',{})
        return (isinstance(ps,dict) and
                ps.get('state') in ('standby','complete','cancelled','error')
                and isinstance(sd,dict) and sd.get('is_active') is False
                and isinstance(vaoc,dict) and vaoc.get('is_started') is False
                and isinstance(handoff,dict) and
                handoff.get('busy') is False)
    except (TypeError,KeyError,AttributeError):
        return False


def _rollback(receipt,ack_offline):
    """Explicit owner rollback; never resume old failed PR40 installer."""
    raw=_load_private_candidate(receipt)
    agent=_build_coordinator(raw)
    # Source readback and private backup checks BEFORE any file mutation.
    agent.file.resume_private_backup(receipt)
    gate=sys.modules['auto_xy_postprint_release_gate_rc16']
    try:
        active,info=_snapshot()
    except (OSError,ValueError,KeyError,InstallerRefused):
        # Offline recovery requires the owner's additional explicit
        # acknowledgement, and only applies when the runtime cannot be
        # queried. It never bypasses a known running print.
        refuse(ack_offline,'PRINTER_RUNTIME_UNAVAILABLE_OFFLINE_ACK_REQUIRED')
    else:
        if info.get('state')=='ready':
            # Under NO circumstance may offline ACK bypass a known busy,
            # paused, unguarded, or VAOC-active printer.
            if not (_probe(gate.after_install,active,info) or
                    _probe(gate.preinstall,active,info)):
                # Explicit EXTRA owner recovery acknowledgement permits
                # correcting a broken-but-idle Klipper addon. It never
                # bypasses known active print/SD/native VAOC/motor activity.
                refuse(ack_offline and
                       _confirmed_idle_even_if_addon_did_not_load(active,info),
                       'ACTIVE_PRINTER_NOT_IDLE_OR_PROTECTED')
        else:
            refuse(ack_offline,
                   'KLIPPER_NOT_READY_OFFLINE_ACK_REQUIRED')
        # Owner accepts responsibility that the printer is physically
        # idle when Klipper is down or not ready. No software exclusivity.
    agent.file.durable_receipt('RESTORE_ORIGINAL_SOURCES_IN_PROGRESS', {
        'phase':'RESTORE_ORIGINAL_SOURCES_IN_PROGRESS',
        'source_state':'MAY_BE_PARTIAL','runtime_state':'UNVERIFIED',
        'reason_code':'OPERATOR_RECOVERY',
        'printer_print_authorized':False,
        'postprint_motion_authorized':False})
    agent.file.restore_sources()
    agent.file.verify_original_sources()
    agent.file.durable_receipt('ORIGINAL_SOURCES_RESTORED',{
        'phase':'ORIGINAL_SOURCES_RESTORED',
        'source_state':'ORIGINAL_HASHES_VERIFIED',
        'runtime_state':'UNVERIFIED',
        'reason_code':'OPERATOR_RECOVERY',
        'printer_print_authorized':False,
        'postprint_motion_authorized':False})
    try:
        _restart()
        _wait_original_runtime()
    except Exception as exc:
        agent.file.durable_receipt('ORIGINAL_RUNTIME_NOT_VERIFIED',{
            'phase':'ORIGINAL_RUNTIME_NOT_VERIFIED',
            'source_state':'ORIGINAL_HASHES_VERIFIED',
            'runtime_state':'UNVERIFIED',
            'reason_code':type(exc).__name__,
            'printer_print_authorized':False,
            'postprint_motion_authorized':False})
        raise InstallationFailure({
            'status':'ORIGINAL_SOURCE_RESTORED_BUT_RUNTIME_NOT_VERIFIED',
            'receipt':str(receipt),
            'exception_type':type(exc).__name__}) from exc
    agent.file.durable_receipt('ORIGINAL_RUNTIME_VERIFIED',{
        'phase':'ORIGINAL_RUNTIME_VERIFIED',
        'source_state':'ORIGINAL_HASHES_VERIFIED',
        'runtime_state':'ORIGINAL_RUNTIME_CONFIRMED',
        'reason_code':'OPERATOR_RECOVERY',
        'printer_print_authorized':False,
        'postprint_motion_authorized':False})
    return {'status':'ORIGINAL_RUNTIME_VERIFIED',
            'source_state':'ORIGINAL_HASHES_VERIFIED',
            'receipt':str(receipt),'postprint_installed':False}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('check','install','status','rollback'))
    parser.add_argument('--receipt',default=None)
    parser.add_argument('--ack-idle-maintenance-window',action='store_true')
    parser.add_argument('--ack-supervised-postprint',action='store_true')
    parser.add_argument('--ack-offline-recovery',action='store_true')
    args=parser.parse_args(argv)
    try:
        # Explicit acknowledgment BEFORE any source download or reads.
        if args.action in ('install','rollback'):
            refuse(args.ack_idle_maintenance_window,
                   'OWNER_MUST_CONFIRM_NO_NEW_PRINTS_DURING_INSTALL_OR_ROLLBACK')
        if args.action=='install':
            refuse(args.ack_supervised_postprint,
                   'SUPERVISED_POSTPRINT_BETA_ACK_REQUIRED')
        if args.action=='rollback':
            refuse(bool(args.receipt),'PRIVATE_RECEIPT_PATH_REQUIRED')
        install_bundled_libraries()
        if args.action=='check':output=_check()
        elif args.action=='install':output=_install()
        elif args.action=='status':output=_readonly_status()
        else:output=_rollback(args.receipt,args.ack_offline_recovery)
        print(json.dumps(output,indent=2,sort_keys=True))
        return 0
    except InstallationFailure as exc:
        print(json.dumps(exc.result,indent=2,sort_keys=True))
        return 2
    except Exception as exc:
        print(json.dumps({'status':'REFUSED',
                          'reason_type':type(exc).__name__,
                          'reason_code':str(exc)[:145]
                              if isinstance(exc,InstallerRefused)
                              else type(exc).__name__,
                          'printer_print_authorized':False},
                         indent=2,sort_keys=True))
        return 2


if __name__=='__main__':
    raise SystemExit(main())
