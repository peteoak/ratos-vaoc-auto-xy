#!/usr/bin/env python3
"""RC16: READ-ONLY private log fingerprints for the failed postprint install.

The owner confirmed all original files and 13/13 protected runtime guards
restored.  This script inspects ONLY bounded Klipper logs and a bounded
journalctl *read* query around the original failed attempt, to establish
whether startup or addon registration failed.

Never reads or prints camera URLs, full configuration, G-code, offset values,
journal entries, tracebacks, usernames, local file paths or secret text. It
classifies known error signatures and emits just counts/booleans and coarse
source names. No writes, sudo, motor/heater/G-code, service restarts or POST.
"""
import argparse
import collections
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess

LOG_ROOT=Path('/home/pi/printer_data/logs')
LOG_PREFIX='klippy.log'
MAX_LOG_BYTES=6*1024*1024
MAX_JOURNAL_BYTES=2*1024*1024
MAX_LOGS=6
# Owner's installer receipt was created 2026-12-22 22:37:40 on the Pi.
# These --since/--until dates use the Pi's local system timezone.
DEFAULT_SINCE='2026-12-22 22:30:00'
DEFAULT_UNTIL='2026-12-22 22:55:00'
CLASSES={
    'postprint_addon_name_present':r'(?i)\bauto_xy_postprint_rc16\b',
    'postprint_source_module':r'(?i)\bauto_xy_postprint_(?:rc16_supervised|end_origin_rc16_lab|cancel_interceptor_rc16_lab|measure_rc16_lab|supervised_rc16_lab)\b',
    'source_import_error':r'(?i)\b(?:ImportError|ModuleNotFoundError|No module named|cannot import name)\b',
    'python_exception':r'(?i)\b(?:AttributeError|TypeError|ValueError|KeyError|IndexError|RuntimeError|NameError|SyntaxError|IndentationError|UnboundLocalError|AssertionError)\b',
    'klipper_config_error':r'(?i)\b(?:Config error|Error loading|Unable to load module|Unknown config section|Option .* is not valid|printer is not ready)\b',
    'gcode_registration_collision':r'(?i)\b(?:already registered|already exists|registered twice|already defined|gcode command .*duplicate|cannot register)\b',
    'postprint_source_rejected':r'(?i)\b(?:Postprint requires|Postprint hook|Postprint wrapper|postprint.*missing|Postprint.*failed|cancel.*interceptor)\b',
    'klipper_service_failed':r'(?i)\b(?:Failed to start|Main process exited|Failed with result|Control process exited|Start request repeated too quickly)\b',
    'klipper_service_started':r'(?i)\b(?:Started Klipper|Starting Klipper|Klippy started|Starting printer)\b',
    'native_end_hook':r'(?i)\b(?:_USER_END_PRINT_PARK|AUTOXY_PRINT_FINISH_GATE)\b',
}
_PATTERNS={name:re.compile(pattern) for name,pattern in CLASSES.items()}
MODULES=('auto_xy_postprint_rc16','auto_xy_ratos_handoff_rc16',
         'rc16_prepare_worker_postprint','auto_xy_gate')
_ERRORS=('source_import_error','python_exception','klipper_config_error',
         'gcode_registration_collision','postprint_source_rejected',
         'klipper_service_failed')


def _limit_bounded(data, max_bytes):
    if len(data)>max_bytes:
        return data[-max_bytes:],True
    return data,False


def _safe_log(path):
    """Check every parent and open O_NOFOLLOW; return bytes only in memory."""
    try:
        for part in (path,*list(path.parents)[:-1]):
            if part.is_symlink():
                return None,'LINKED_PATH'
        first=path.lstat()
        if not stat.S_ISREG(first.st_mode) or first.st_nlink!=1:
            return None,'UNSAFE_FILE_TYPE'
        if first.st_size<0 or first.st_size>64*1024*1024:
            return None,'OVERSIZE'
        fd=os.open(str(path),os.O_RDONLY|getattr(os,'O_NOFOLLOW',0))
        try:
            with os.fdopen(fd,'rb') as stream:
                begin=os.fstat(stream.fileno())
                if begin.st_dev!=first.st_dev or begin.st_ino!=first.st_ino:
                    return None,'CHANGED_WHILE_OPENING'
                if first.st_size>MAX_LOG_BYTES:
                    stream.seek(first.st_size-MAX_LOG_BYTES)
                data=stream.read(MAX_LOG_BYTES+1)
                end=os.fstat(stream.fileno())
                if (begin.st_dev,begin.st_ino,begin.st_size,begin.st_mtime_ns)!=(
                    end.st_dev,end.st_ino,end.st_size,end.st_mtime_ns):
                    return None,'CHANGED_WHILE_READING'
        except OSError:
            return None,'READ_FAILED'
        return data,None
    except FileNotFoundError:
        return None,'NOT_FOUND'
    except OSError:
        return None,'READ_FAILED'


def _analyze(raw):
    """Inspect decoded log lines internally, emit only pattern identifiers."""
    if not raw:
        return {'line_count':0,'category_count':{},
                'error_context_counts':{},'last_error_categories':[]}
    lines=raw.decode('utf-8','replace').splitlines()
    counts=collections.Counter()
    context=collections.Counter()
    recent=[]
    for i,line in enumerate(lines):
        matches=[name for name,regex in _PATTERNS.items() if regex.search(line)]
        counts.update(matches)
        errors=[name for name in matches if name in _ERRORS]
        if errors:
            recent.extend(errors)
            # Coarse source attribution, never output matched log contents.
            nearby='\n'.join(lines[max(0,i-8):min(len(lines),i+8)])
            for module in MODULES:
                if module in nearby:
                    context[module]+=1
    return {
        'line_count':len(lines),
        'category_count':dict(sorted(counts.items())),
        'error_context_counts':dict(sorted(context.items())),
        'last_error_categories':recent[-12:],
        'note':'Categories are keyword matches only; may include historical events and false positives',
    }


def _journal(since,until):
    path=shutil.which('journalctl')
    if not path:
        return {'status':'JOURNALCTL_NOT_FOUND'}
    # Only read journal; no sudo, no unit/service operations. System local
    # timezone is used, not assumed from the ChatGPT user's timezone.
    argv=[path,'--unit=klipper.service','--no-pager','--output=cat',
          '--lines=4000','--since',since,'--until',until]
    try:
        proc=subprocess.run(
            argv,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,check=False,timeout=9)
        if proc.returncode!=0:
            return {'status':'UNAVAILABLE','return_code':proc.returncode}
        raw,tail_only=_limit_bounded(proc.stdout,MAX_JOURNAL_BYTES)
        result=_analyze(raw)
        return {'status':'READ_ONLY','tail_only':tail_only,**result}
    except (OSError,subprocess.TimeoutExpired) as exc:
        return {'status':'UNAVAILABLE','error_type':type(exc).__name__}


def audit(since=DEFAULT_SINCE,until=DEFAULT_UNTIL):
    data={
        'tool':'RC16_POSTPRINT_FAILED_INSTALL_PRIVATE_LOG_CLASSIFIER',
        'scope':'Klipper service and bounded klippy.log error categories',
        'service_was_not_restarted':True,
        'gcode_sent':False,
        'no_printer_files_modified':True,
        'configuration_and_offsets_untouched':True,
        'postprint_beta_installer_still_suspended':True,
        'printer_state_not_changed_or_revalidated':True,
        'historical_install_failure_cause_proven':False,
        'journal_window_in_pi_local_time':{'since':since,'until':until},
        'journal':_journal(since,until),
        'log_files':[],
    }
    if LOG_ROOT.is_symlink() or not LOG_ROOT.is_dir():
        data['log_inventory_status']='NOT_AVAILABLE_OR_LINKED'
        return data
    paths=sorted(LOG_ROOT.glob('klippy.log*'),key=lambda p:p.name)
    paths=paths[-MAX_LOGS:]
    for path in paths:
        if not path.name.startswith(LOG_PREFIX):
            continue
        raw,error=_safe_log(path)
        entry={'log_file_index':len(data['log_files'])+1,
               'kind':'klippy',
               'read_status':error or 'READ_ONLY'}
        if raw is not None:
            entry.update(_analyze(raw))
        data['log_files'].append(entry)
    return data


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--since',default=DEFAULT_SINCE)
    ap.add_argument('--until',default=DEFAULT_UNTIL)
    args=ap.parse_args()
    for value in (args.since,args.until):
        if not re.fullmatch(r'\d{4}-\d\d-\d\d \d\d:\d\d:\d\d',value):
            ap.error('Use YYYY-MM-DD HH:MM:SS, in the Pi local time')
    print(json.dumps(audit(args.since,args.until),sort_keys=True,indent=2))
