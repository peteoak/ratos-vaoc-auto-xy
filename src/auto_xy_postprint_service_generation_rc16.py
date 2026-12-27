"""RC16 supervised postprint: independently prove Klipper service generation.

Pure Python 3.9, no subprocesses, no filesystem writes, no printer APIs.
Models standard systemd show properties before and after the
OWNER-controlled, explicit service restart action. This is not a guarantee
that the printed object's travel clearance is safe; that is a separate
owner-supervised hardware step.

A successful sudo/systemctl exit status or a currently running old service
is NOT proof of a new generation. Require an observable changed invocation
ID (preferred) or MainPID (conservative fallback) AND active running
service, then permit the separate strict Klipper loaded-runtime verification.
"""
import re

INVOCATION=re.compile(r'^[0-9a-fA-F]{32}$')


class GenerationRefused(ValueError):
    pass


def snapshot(service):
    """Parse only allowlisted, harmless machine-generated unit properties."""
    if not isinstance(service,dict):
        raise GenerationRefused('KLIPPER_RESTART_SERVICE_STATUS_MISSING')
    pid=service.get('MainPID')
    if not isinstance(pid,(str,int)) or not str(pid).isdigit():
        raise GenerationRefused('KLIPPER_RESTART_MAINPID_UNKNOWN')
    pid=int(pid)
    if pid<0 or pid>2**31-1:
        raise GenerationRefused('KLIPPER_RESTART_MAINPID_INVALID')
    invocation=service.get('InvocationID','')
    if not isinstance(invocation,str):
        raise GenerationRefused('KLIPPER_RESTART_INVOCATIONID_INVALID')
    invocation=(invocation.lower()
                if INVOCATION.fullmatch(invocation) and
                   invocation.lower()!='0'*32 else '')
    return {
        'pid':pid,
        'invocation':invocation,
        'active':service.get('ActiveState')=='active',
        'running':service.get('SubState')=='running',
    }


def baseline(before,allow_stopped=False):
    old=snapshot(before)
    if not (old['active'] and old['running'] and old['pid']>0):
        if not allow_stopped:
            raise GenerationRefused('KLIPPER_RESTART_BASELINE_NOT_RUNNING')
        # Recovery ONLY: the first attempted restart may have left
        # Klipper stopped. An old inactive PID=0 may be accepted as a
        # baseline when an operator-controlled rollback is already in
        # progress, but fresh service-start and runtime guards are still
        # required. Initial installation may NEVER use this exception.
        if old['active'] or old['pid']!=0:
            raise GenerationRefused('KLIPPER_RESTART_BASELINE_NOT_RUNNING')
    return old


def new_generation(old,candidate):
    """Accept only a different, actively running unit generation."""
    now=snapshot(candidate)
    if not (now['active'] and now['running'] and now['pid']>0):
        return False
    # A nonempty InvocationID on both sides is stronger than PID alone,
    # which can be reused across sessions. Do not accept a changed PID
    # when systemd explicitly says it is the SAME unit invocation.
    if old['invocation'] and now['invocation']:
        return old['invocation']!=now['invocation']
    return old['pid']!=now['pid']


def stable_new_generation(old,first,second):
    """Two stable consecutive polls guard against transient service states."""
    if not new_generation(old,first) or not new_generation(old,second):
        return False
    a=snapshot(first)
    b=snapshot(second)
    return (a['pid']==b['pid'] and
            a['invocation']==b['invocation'])


def restart_class(exc=None,returncode=None):
    """Map only safe error kinds; never accept subprocess output as a code."""
    if returncode is not None:
        if isinstance(returncode,int) and 0<returncode<256:
            return 'KLIPPER_RESTART_NONZERO_EXIT_'+str(returncode)
        return 'KLIPPER_RESTART_SUBPROCESS_FAILURE'
    name=type(exc).__name__ if exc is not None else ''
    if name=='TimeoutExpired':
        return 'KLIPPER_RESTART_TIMEOUT'
    if name in ('OSError','FileNotFoundError','PermissionError'):
        return 'KLIPPER_RESTART_OSERROR'
    return 'KLIPPER_RESTART_SUBPROCESS_FAILURE'
