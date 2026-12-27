"""RC16 postprint installer TRANSACTION STATE MACHINE (source-only).

No privileged actions, network, printer APIs, service or filesystem I/O.
All operations are supplied by a future source-pinned adapter. Crucially,
source restore and Klipper service restart are SEPARATE facts, persisted in
independent phases. Historical PR40 reported rollback failure even when
file restoration succeeded but the subsequent service restart refused.

Importing or calling this module alone does not authorize a deployment.
No release installer uses this code until exact-source qualification.
It validates operation order and truthful receipt phases only.

Python 3.9. No unbounded retries or unguarded catch-and-continue.
"""
import re

PHASES={
    'PRECHECK', 'READ_ONLY_PREFLIGHT_PASS', 'BACKUP_FAILED', 'BACKUP_COMPLETE',
    'PREAPPLY_REFUSED', 'SOURCE_INSTALL_IN_PROGRESS', 'SOURCES_INSTALLED',
    'SERVICE_START_REQUESTED', 'VERIFY_NEW_RUNTIME',
    'NEW_RUNTIME_VERIFIED', 'INSTALL_FAILED',
    'RESTORE_ORIGINAL_SOURCES_IN_PROGRESS', 'SOURCE_RESTORE_FAILED',
    'ORIGINAL_SOURCES_RESTORED', 'ORIGINAL_SOURCE_RESTORE_UNVERIFIED',
    'ORIGINAL_SERVICE_RESTART_REQUESTED', 'ORIGINAL_RUNTIME_CHECK_REQUESTED',
    'ORIGINAL_RUNTIME_VERIFIED', 'ORIGINAL_RUNTIME_NOT_VERIFIED',
}
_SAFE_REASON=re.compile(r'[^A-Za-z0-9_ ]+')
# Only fixed, code-owned restart failure reasons are permitted in private
# receipts. Exception text from any other source may include credentials,
# G-code, private path names or camera setup and is NEVER persisted.
_SAFE_RESTART_REASON=re.compile(
    r'^KLIPPER_RESTART_(?:'
    r'NONZERO_EXIT_[0-9]{1,3}|'
    r'TIMEOUT|OSERROR|COMMAND_MISSING|SUBPROCESS_FAILURE'
    r')$')


class TransactionRefused(RuntimeError):
    def __init__(self, result):
        self.result=result
        super().__init__(result['phase']+': '+str(result.get('reason_code','REFUSED')))


def _reason(exc):
    # Preserve only our explicit, allowlisted restart-failure code. This
    # distinguishes a timed-out systemctl, a nonzero exit and a missing
    # executable without leaking sudo output or any user data. The old
    # release logged only "InstallerRefused" for both restart attempts.
    if type(exc).__name__=='InstallerRefused':
        proposed=str(exc)
        if _SAFE_RESTART_REASON.fullmatch(proposed):
            return proposed
    # Never include arbitrary exception text, source paths, credentials,
    # private logs, printer.cfg content or camera data.
    return _SAFE_REASON.sub('_',type(exc).__name__)[:70]


def orchestrate(*, prove_idle_and_restart_capability,
                backup_originals, apply_new_sources, restart_klipper,
                verify_new_runtime, restore_sources,
                verify_original_sources, verify_original_runtime,
                durable_receipt, before_apply=None):
    """Run a fail-safe transition plan with a caller-owned durable journal.

    Every callback is a named, synchronous action that must raise on failure.
    durable_receipt(phase, metadata) must atomically commit the phase to
    private storage, and must not silently return without persisting it.
    All physical idle, source-hash, backup and service checks are performed
    by a future independently audited caller; these are NOT proof of that
    caller's correctness.

    Success returns a dict with source/runtime states. Any incomplete
    installation or recovery raises TransactionRefused with separate source
    and runtime statuses. No print authorization is ever returned.
    """
    def commit(phase, **facts):
        if phase not in PHASES:
            raise ValueError('Unknown transaction phase')
        payload={
            'phase':phase,
            'source_state':facts.get('source_state','UNVERIFIED'),
            'runtime_state':facts.get('runtime_state','UNVERIFIED'),
            'reason_code':facts.get('reason_code',''),
            'printer_print_authorized':False,
            'postprint_motion_authorized':False,
        }
        durable_receipt(phase,dict(payload))
        return payload

    # All prechecks are READ ONLY. Restart capability check must be
    # completed before any source mutation or new service command.
    try:
        prove_idle_and_restart_capability()
    except Exception as exc:
        raise TransactionRefused({
            'phase':'PRECHECK',
            'source_state':'UNMODIFIED_BY_THIS_TRANSACTION',
            'runtime_state':'UNVERIFIED',
            'reason_code':_reason(exc),
            'printer_print_authorized':False,
            'postprint_motion_authorized':False,
        })
    commit('READ_ONLY_PREFLIGHT_PASS',
           source_state='ORIGINAL_PRESUMED',
           runtime_state='ORIGINAL_RUNTIME_CONFIRMED')
    # Backup/receipt failures must prevent file replacement. Never run
    # restart/restore just because an initial backup was incomplete.
    try:
        backup_originals()
        commit('BACKUP_COMPLETE',
               source_state='ORIGINAL_BACKED_UP',
               runtime_state='ORIGINAL_RUNTIME_CONFIRMED')
    except Exception as exc:
        reason=_reason(exc)
        try:
            record=commit('BACKUP_FAILED',
                          source_state='UNMODIFIED_BY_THIS_TRANSACTION',
                          runtime_state='ORIGINAL_RUNTIME_CONFIRMED',
                          reason_code=reason)
        except Exception:
            record={'phase':'BACKUP_FAILED',
                    'source_state':'UNMODIFIED_BY_THIS_TRANSACTION',
                    'runtime_state':'ORIGINAL_RUNTIME_CONFIRMED',
                    'reason_code':'PRIVATE_BACKUP_OR_RECEIPT_FAILED',
                    'printer_print_authorized':False,
                    'postprint_motion_authorized':False}
        raise TransactionRefused(record)

    # Re-read active printer state AFTER the private backup, BEFORE touching
    # a single live source byte. If the printer became busy, there is
    # nothing to restore and NO Klipper restart may be requested. This
    # explicitly prevents the previous test-path hazard: an idle check
    # that fails inside apply_new_sources would otherwise invoke a
    # destructive rollback/service restart while a new print was running.
    try:
        if before_apply is not None:
            before_apply()
    except Exception as exc:
        try:
            record=commit('PREAPPLY_REFUSED',
                          source_state='UNMODIFIED_BY_THIS_TRANSACTION',
                          runtime_state='ORIGINAL_RUNTIME_UNCHANGED',
                          reason_code=_reason(exc))
        except Exception:
            record={'phase':'PREAPPLY_REFUSED',
                    'source_state':'UNMODIFIED_BY_THIS_TRANSACTION',
                    'runtime_state':'ORIGINAL_RUNTIME_UNCHANGED',
                    'reason_code':'RECEIPT_WRITE_FAILED',
                    'printer_print_authorized':False,
                    'postprint_motion_authorized':False}
        raise TransactionRefused(record)

    try:
        commit('SOURCE_INSTALL_IN_PROGRESS',
               source_state='MAY_BE_PARTIAL',
               runtime_state='ORIGINAL_RUNTIME_CONFIRMED')
        apply_new_sources()
        commit('SOURCES_INSTALLED',
               source_state='NEW_SOURCE_VERIFIED')
        commit('SERVICE_START_REQUESTED',
               source_state='NEW_SOURCE_VERIFIED')
        restart_klipper()
        commit('VERIFY_NEW_RUNTIME',
               source_state='NEW_SOURCE_VERIFIED')
        verify_new_runtime()
        return commit('NEW_RUNTIME_VERIFIED',
                      source_state='NEW_SOURCE_VERIFIED',
                      runtime_state='NEW_RUNTIME_CONFIRMED')
    except Exception as original_error:
        primary_reason=_reason(original_error)
        try:
            commit('INSTALL_FAILED',
                   source_state='MAY_BE_PARTIAL',
                   reason_code=primary_reason)
            commit('RESTORE_ORIGINAL_SOURCES_IN_PROGRESS',
                   source_state='MAY_BE_PARTIAL',
                   reason_code=primary_reason)
        except Exception:
            # Cannot safely continue if the durable journal fails.
            raise TransactionRefused({
                'phase':'ORIGINAL_SOURCE_RESTORE_UNVERIFIED',
                'source_state':'MAY_BE_PARTIAL',
                'runtime_state':'UNVERIFIED',
                'reason_code':'RECEIPT_WRITE_FAILED',
                'printer_print_authorized':False,
                'postprint_motion_authorized':False,
            })
        try:
            restore_sources()
        except Exception as restore_error:
            result=commit('SOURCE_RESTORE_FAILED',
                          source_state='MAY_BE_PARTIAL',
                          reason_code=_reason(restore_error))
            raise TransactionRefused(result)
        try:
            verify_original_sources()
        except Exception as verify_error:
            result=commit('ORIGINAL_SOURCE_RESTORE_UNVERIFIED',
                          source_state='UNKNOWN',
                          reason_code=_reason(verify_error))
            raise TransactionRefused(result)
        # Persist the *fact* of restored originals BEFORE trying to start
        # Klipper again; PR40 conflated a failed restart with failed restore.
        commit('ORIGINAL_SOURCES_RESTORED',
               source_state='ORIGINAL_HASHES_VERIFIED',
               reason_code=primary_reason)
        try:
            commit('ORIGINAL_SERVICE_RESTART_REQUESTED',
                   source_state='ORIGINAL_HASHES_VERIFIED',
                   reason_code=primary_reason)
            restart_klipper()
            commit('ORIGINAL_RUNTIME_CHECK_REQUESTED',
                   source_state='ORIGINAL_HASHES_VERIFIED',
                   reason_code=primary_reason)
            verify_original_runtime()
        except Exception as restart_or_verify_error:
            result=commit('ORIGINAL_RUNTIME_NOT_VERIFIED',
                          source_state='ORIGINAL_HASHES_VERIFIED',
                          runtime_state='UNVERIFIED',
                          reason_code=_reason(restart_or_verify_error))
            raise TransactionRefused(result)
        result=commit('ORIGINAL_RUNTIME_VERIFIED',
                      source_state='ORIGINAL_HASHES_VERIFIED',
                      runtime_state='ORIGINAL_RUNTIME_CONFIRMED',
                      reason_code=primary_reason)
        raise TransactionRefused(result)
)


class TransactionRefused(RuntimeError):
    def __init__(self, result):
        self.result=result
        super().__init__(result['phase']+': '+str(result.get('reason_code','REFUSED')))


def _reason(exc):
    # Never include exception text, local paths, camera credentials,
    # printer.cfg content, private logs or user data in a receipt.
    return _SAFE_REASON.sub('_',type(exc).__name__)[:70]


def orchestrate(*, prove_idle_and_restart_capability,
                backup_originals, apply_new_sources, restart_klipper,
                verify_new_runtime, restore_sources,
                verify_original_sources, verify_original_runtime,
                durable_receipt, before_apply=None):
    """Run a fail-safe transition plan with a caller-owned durable journal.

    Every callback is a named, synchronous action that must raise on failure.
    durable_receipt(phase, metadata) must atomically commit the phase to
    private storage, and must not silently return without persisting it.
    All physical idle, source-hash, backup and service checks are performed
    by a future independently audited caller; these are NOT proof of that
    caller's correctness.

    Success returns a dict with source/runtime states. Any incomplete
    installation or recovery raises TransactionRefused with separate source
    and runtime statuses. No print authorization is ever returned.
    """
    def commit(phase, **facts):
        if phase not in PHASES:
            raise ValueError('Unknown transaction phase')
        payload={
            'phase':phase,
            'source_state':facts.get('source_state','UNVERIFIED'),
            'runtime_state':facts.get('runtime_state','UNVERIFIED'),
            'reason_code':facts.get('reason_code',''),
            'printer_print_authorized':False,
            'postprint_motion_authorized':False,
        }
        durable_receipt(phase,dict(payload))
        return payload

    # All prechecks are READ ONLY. Restart capability check must be
    # completed before any source mutation or new service command.
    try:
        prove_idle_and_restart_capability()
    except Exception as exc:
        raise TransactionRefused({
            'phase':'PRECHECK',
            'source_state':'UNMODIFIED_BY_THIS_TRANSACTION',
            'runtime_state':'UNVERIFIED',
            'reason_code':_reason(exc),
            'printer_print_authorized':False,
            'postprint_motion_authorized':False,
        })
    commit('READ_ONLY_PREFLIGHT_PASS',
           source_state='ORIGINAL_PRESUMED',
           runtime_state='ORIGINAL_RUNTIME_CONFIRMED')
    # Backup/receipt failures must prevent file replacement. Never run
    # restart/restore just because an initial backup was incomplete.
    try:
        backup_originals()
        commit('BACKUP_COMPLETE',
               source_state='ORIGINAL_BACKED_UP',
               runtime_state='ORIGINAL_RUNTIME_CONFIRMED')
    except Exception as exc:
        reason=_reason(exc)
        try:
            record=commit('BACKUP_FAILED',
                          source_state='UNMODIFIED_BY_THIS_TRANSACTION',
                          runtime_state='ORIGINAL_RUNTIME_CONFIRMED',
                          reason_code=reason)
        except Exception:
            record={'phase':'BACKUP_FAILED',
                    'source_state':'UNMODIFIED_BY_THIS_TRANSACTION',
                    'runtime_state':'ORIGINAL_RUNTIME_CONFIRMED',
                    'reason_code':'PRIVATE_BACKUP_OR_RECEIPT_FAILED',
                    'printer_print_authorized':False,
                    'postprint_motion_authorized':False}
        raise TransactionRefused(record)

    # Re-read active printer state AFTER the private backup, BEFORE touching
    # a single live source byte. If the printer became busy, there is
    # nothing to restore and NO Klipper restart may be requested. This
    # explicitly prevents the previous test-path hazard: an idle check
    # that fails inside apply_new_sources would otherwise invoke a
    # destructive rollback/service restart while a new print was running.
    try:
        if before_apply is not None:
            before_apply()
    except Exception as exc:
        try:
            record=commit('PREAPPLY_REFUSED',
                          source_state='UNMODIFIED_BY_THIS_TRANSACTION',
                          runtime_state='ORIGINAL_RUNTIME_UNCHANGED',
                          reason_code=_reason(exc))
        except Exception:
            record={'phase':'PREAPPLY_REFUSED',
                    'source_state':'UNMODIFIED_BY_THIS_TRANSACTION',
                    'runtime_state':'ORIGINAL_RUNTIME_UNCHANGED',
                    'reason_code':'RECEIPT_WRITE_FAILED',
                    'printer_print_authorized':False,
                    'postprint_motion_authorized':False}
        raise TransactionRefused(record)

    try:
        commit('SOURCE_INSTALL_IN_PROGRESS',
               source_state='MAY_BE_PARTIAL',
               runtime_state='ORIGINAL_RUNTIME_CONFIRMED')
        apply_new_sources()
        commit('SOURCES_INSTALLED',
               source_state='NEW_SOURCE_VERIFIED')
        commit('SERVICE_START_REQUESTED',
               source_state='NEW_SOURCE_VERIFIED')
        restart_klipper()
        commit('VERIFY_NEW_RUNTIME',
               source_state='NEW_SOURCE_VERIFIED')
        verify_new_runtime()
        return commit('NEW_RUNTIME_VERIFIED',
                      source_state='NEW_SOURCE_VERIFIED',
                      runtime_state='NEW_RUNTIME_CONFIRMED')
    except Exception as original_error:
        primary_reason=_reason(original_error)
        try:
            commit('INSTALL_FAILED',
                   source_state='MAY_BE_PARTIAL',
                   reason_code=primary_reason)
            commit('RESTORE_ORIGINAL_SOURCES_IN_PROGRESS',
                   source_state='MAY_BE_PARTIAL',
                   reason_code=primary_reason)
        except Exception:
            # Cannot safely continue if the durable journal fails.
            raise TransactionRefused({
                'phase':'ORIGINAL_SOURCE_RESTORE_UNVERIFIED',
                'source_state':'MAY_BE_PARTIAL',
                'runtime_state':'UNVERIFIED',
                'reason_code':'RECEIPT_WRITE_FAILED',
                'printer_print_authorized':False,
                'postprint_motion_authorized':False,
            })
        try:
            restore_sources()
        except Exception as restore_error:
            result=commit('SOURCE_RESTORE_FAILED',
                          source_state='MAY_BE_PARTIAL',
                          reason_code=_reason(restore_error))
            raise TransactionRefused(result)
        try:
            verify_original_sources()
        except Exception as verify_error:
            result=commit('ORIGINAL_SOURCE_RESTORE_UNVERIFIED',
                          source_state='UNKNOWN',
                          reason_code=_reason(verify_error))
            raise TransactionRefused(result)
        # Persist the *fact* of restored originals BEFORE trying to start
        # Klipper again; PR40 conflated a failed restart with failed restore.
        commit('ORIGINAL_SOURCES_RESTORED',
               source_state='ORIGINAL_HASHES_VERIFIED',
               reason_code=primary_reason)
        try:
            commit('ORIGINAL_SERVICE_RESTART_REQUESTED',
                   source_state='ORIGINAL_HASHES_VERIFIED',
                   reason_code=primary_reason)
            restart_klipper()
            commit('ORIGINAL_RUNTIME_CHECK_REQUESTED',
                   source_state='ORIGINAL_HASHES_VERIFIED',
                   reason_code=primary_reason)
            verify_original_runtime()
        except Exception as restart_or_verify_error:
            result=commit('ORIGINAL_RUNTIME_NOT_VERIFIED',
                          source_state='ORIGINAL_HASHES_VERIFIED',
                          runtime_state='UNVERIFIED',
                          reason_code=_reason(restart_or_verify_error))
            raise TransactionRefused(result)
        result=commit('ORIGINAL_RUNTIME_VERIFIED',
                      source_state='ORIGINAL_HASHES_VERIFIED',
                      runtime_state='ORIGINAL_RUNTIME_CONFIRMED',
                      reason_code=primary_reason)
        raise TransactionRefused(result)
)


class TransactionRefused(RuntimeError):
    def __init__(self, result):
        self.result=result
        super().__init__(result['phase']+': '+str(result.get('reason_code','REFUSED')))


def _reason(exc):
    # Preserve only our explicit, allowlisted restart-failure code. This
    # distinguishes a timed-out systemctl, a nonzero exit and a missing
    # executable without leaking sudo output or any user data. The old
    # release logged only "InstallerRefused" for both restart attempts.
    if type(exc).__name__=='InstallerRefused':
        proposed=str(exc)
        if _SAFE_RESTART_REASON.fullmatch(proposed):
            return proposed
    # Never include arbitrary exception text, source paths, credentials,
    # private logs, printer.cfg content or camera data.
    return _SAFE_REASON.sub('_',type(exc).__name__)[:70]


def orchestrate(*, prove_idle_and_restart_capability,
                backup_originals, apply_new_sources, restart_klipper,
                verify_new_runtime, restore_sources,
                verify_original_sources, verify_original_runtime,
                durable_receipt, before_apply=None):
    """Run a fail-safe transition plan with a caller-owned durable journal.

    Every callback is a named, synchronous action that must raise on failure.
    durable_receipt(phase, metadata) must atomically commit the phase to
    private storage, and must not silently return without persisting it.
    All physical idle, source-hash, backup and service checks are performed
    by a future independently audited caller; these are NOT proof of that
    caller's correctness.

    Success returns a dict with source/runtime states. Any incomplete
    installation or recovery raises TransactionRefused with separate source
    and runtime statuses. No print authorization is ever returned.
    """
    def commit(phase, **facts):
        if phase not in PHASES:
            raise ValueError('Unknown transaction phase')
        payload={
            'phase':phase,
            'source_state':facts.get('source_state','UNVERIFIED'),
            'runtime_state':facts.get('runtime_state','UNVERIFIED'),
            'reason_code':facts.get('reason_code',''),
            'printer_print_authorized':False,
            'postprint_motion_authorized':False,
        }
        durable_receipt(phase,dict(payload))
        return payload

    # All prechecks are READ ONLY. Restart capability check must be
    # completed before any source mutation or new service command.
    try:
        prove_idle_and_restart_capability()
    except Exception as exc:
        raise TransactionRefused({
            'phase':'PRECHECK',
            'source_state':'UNMODIFIED_BY_THIS_TRANSACTION',
            'runtime_state':'UNVERIFIED',
            'reason_code':_reason(exc),
            'printer_print_authorized':False,
            'postprint_motion_authorized':False,
        })
    commit('READ_ONLY_PREFLIGHT_PASS',
           source_state='ORIGINAL_PRESUMED',
           runtime_state='ORIGINAL_RUNTIME_CONFIRMED')
    # Backup/receipt failures must prevent file replacement. Never run
    # restart/restore just because an initial backup was incomplete.
    try:
        backup_originals()
        commit('BACKUP_COMPLETE',
               source_state='ORIGINAL_BACKED_UP',
               runtime_state='ORIGINAL_RUNTIME_CONFIRMED')
    except Exception as exc:
        reason=_reason(exc)
        try:
            record=commit('BACKUP_FAILED',
                          source_state='UNMODIFIED_BY_THIS_TRANSACTION',
                          runtime_state='ORIGINAL_RUNTIME_CONFIRMED',
                          reason_code=reason)
        except Exception:
            record={'phase':'BACKUP_FAILED',
                    'source_state':'UNMODIFIED_BY_THIS_TRANSACTION',
                    'runtime_state':'ORIGINAL_RUNTIME_CONFIRMED',
                    'reason_code':'PRIVATE_BACKUP_OR_RECEIPT_FAILED',
                    'printer_print_authorized':False,
                    'postprint_motion_authorized':False}
        raise TransactionRefused(record)

    # Re-read active printer state AFTER the private backup, BEFORE touching
    # a single live source byte. If the printer became busy, there is
    # nothing to restore and NO Klipper restart may be requested. This
    # explicitly prevents the previous test-path hazard: an idle check
    # that fails inside apply_new_sources would otherwise invoke a
    # destructive rollback/service restart while a new print was running.
    try:
        if before_apply is not None:
            before_apply()
    except Exception as exc:
        try:
            record=commit('PREAPPLY_REFUSED',
                          source_state='UNMODIFIED_BY_THIS_TRANSACTION',
                          runtime_state='ORIGINAL_RUNTIME_UNCHANGED',
                          reason_code=_reason(exc))
        except Exception:
            record={'phase':'PREAPPLY_REFUSED',
                    'source_state':'UNMODIFIED_BY_THIS_TRANSACTION',
                    'runtime_state':'ORIGINAL_RUNTIME_UNCHANGED',
                    'reason_code':'RECEIPT_WRITE_FAILED',
                    'printer_print_authorized':False,
                    'postprint_motion_authorized':False}
        raise TransactionRefused(record)

    try:
        commit('SOURCE_INSTALL_IN_PROGRESS',
               source_state='MAY_BE_PARTIAL',
               runtime_state='ORIGINAL_RUNTIME_CONFIRMED')
        apply_new_sources()
        commit('SOURCES_INSTALLED',
               source_state='NEW_SOURCE_VERIFIED')
        commit('SERVICE_START_REQUESTED',
               source_state='NEW_SOURCE_VERIFIED')
        restart_klipper()
        commit('VERIFY_NEW_RUNTIME',
               source_state='NEW_SOURCE_VERIFIED')
        verify_new_runtime()
        return commit('NEW_RUNTIME_VERIFIED',
                      source_state='NEW_SOURCE_VERIFIED',
                      runtime_state='NEW_RUNTIME_CONFIRMED')
    except Exception as original_error:
        primary_reason=_reason(original_error)
        try:
            commit('INSTALL_FAILED',
                   source_state='MAY_BE_PARTIAL',
                   reason_code=primary_reason)
            commit('RESTORE_ORIGINAL_SOURCES_IN_PROGRESS',
                   source_state='MAY_BE_PARTIAL',
                   reason_code=primary_reason)
        except Exception:
            # Cannot safely continue if the durable journal fails.
            raise TransactionRefused({
                'phase':'ORIGINAL_SOURCE_RESTORE_UNVERIFIED',
                'source_state':'MAY_BE_PARTIAL',
                'runtime_state':'UNVERIFIED',
                'reason_code':'RECEIPT_WRITE_FAILED',
                'printer_print_authorized':False,
                'postprint_motion_authorized':False,
            })
        try:
            restore_sources()
        except Exception as restore_error:
            result=commit('SOURCE_RESTORE_FAILED',
                          source_state='MAY_BE_PARTIAL',
                          reason_code=_reason(restore_error))
            raise TransactionRefused(result)
        try:
            verify_original_sources()
        except Exception as verify_error:
            result=commit('ORIGINAL_SOURCE_RESTORE_UNVERIFIED',
                          source_state='UNKNOWN',
                          reason_code=_reason(verify_error))
            raise TransactionRefused(result)
        # Persist the *fact* of restored originals BEFORE trying to start
        # Klipper again; PR40 conflated a failed restart with failed restore.
        commit('ORIGINAL_SOURCES_RESTORED',
               source_state='ORIGINAL_HASHES_VERIFIED',
               reason_code=primary_reason)
        try:
            commit('ORIGINAL_SERVICE_RESTART_REQUESTED',
                   source_state='ORIGINAL_HASHES_VERIFIED',
                   reason_code=primary_reason)
            restart_klipper()
            commit('ORIGINAL_RUNTIME_CHECK_REQUESTED',
                   source_state='ORIGINAL_HASHES_VERIFIED',
                   reason_code=primary_reason)
            verify_original_runtime()
        except Exception as restart_or_verify_error:
            result=commit('ORIGINAL_RUNTIME_NOT_VERIFIED',
                          source_state='ORIGINAL_HASHES_VERIFIED',
                          runtime_state='UNVERIFIED',
                          reason_code=_reason(restart_or_verify_error))
            raise TransactionRefused(result)
        result=commit('ORIGINAL_RUNTIME_VERIFIED',
                      source_state='ORIGINAL_HASHES_VERIFIED',
                      runtime_state='ORIGINAL_RUNTIME_CONFIRMED',
                      reason_code=primary_reason)
        raise TransactionRefused(result)
)


class TransactionRefused(RuntimeError):
    def __init__(self, result):
        self.result=result
        super().__init__(result['phase']+': '+str(result.get('reason_code','REFUSED')))


def _reason(exc):
    # Never include exception text, local paths, camera credentials,
    # printer.cfg content, private logs or user data in a receipt.
    return _SAFE_REASON.sub('_',type(exc).__name__)[:70]


def orchestrate(*, prove_idle_and_restart_capability,
                backup_originals, apply_new_sources, restart_klipper,
                verify_new_runtime, restore_sources,
                verify_original_sources, verify_original_runtime,
                durable_receipt, before_apply=None):
    """Run a fail-safe transition plan with a caller-owned durable journal.

    Every callback is a named, synchronous action that must raise on failure.
    durable_receipt(phase, metadata) must atomically commit the phase to
    private storage, and must not silently return without persisting it.
    All physical idle, source-hash, backup and service checks are performed
    by a future independently audited caller; these are NOT proof of that
    caller's correctness.

    Success returns a dict with source/runtime states. Any incomplete
    installation or recovery raises TransactionRefused with separate source
    and runtime statuses. No print authorization is ever returned.
    """
    def commit(phase, **facts):
        if phase not in PHASES:
            raise ValueError('Unknown transaction phase')
        payload={
            'phase':phase,
            'source_state':facts.get('source_state','UNVERIFIED'),
            'runtime_state':facts.get('runtime_state','UNVERIFIED'),
            'reason_code':facts.get('reason_code',''),
            'printer_print_authorized':False,
            'postprint_motion_authorized':False,
        }
        durable_receipt(phase,dict(payload))
        return payload

    # All prechecks are READ ONLY. Restart capability check must be
    # completed before any source mutation or new service command.
    try:
        prove_idle_and_restart_capability()
    except Exception as exc:
        raise TransactionRefused({
            'phase':'PRECHECK',
            'source_state':'UNMODIFIED_BY_THIS_TRANSACTION',
            'runtime_state':'UNVERIFIED',
            'reason_code':_reason(exc),
            'printer_print_authorized':False,
            'postprint_motion_authorized':False,
        })
    commit('READ_ONLY_PREFLIGHT_PASS',
           source_state='ORIGINAL_PRESUMED',
           runtime_state='ORIGINAL_RUNTIME_CONFIRMED')
    # Backup/receipt failures must prevent file replacement. Never run
    # restart/restore just because an initial backup was incomplete.
    try:
        backup_originals()
        commit('BACKUP_COMPLETE',
               source_state='ORIGINAL_BACKED_UP',
               runtime_state='ORIGINAL_RUNTIME_CONFIRMED')
    except Exception as exc:
        reason=_reason(exc)
        try:
            record=commit('BACKUP_FAILED',
                          source_state='UNMODIFIED_BY_THIS_TRANSACTION',
                          runtime_state='ORIGINAL_RUNTIME_CONFIRMED',
                          reason_code=reason)
        except Exception:
            record={'phase':'BACKUP_FAILED',
                    'source_state':'UNMODIFIED_BY_THIS_TRANSACTION',
                    'runtime_state':'ORIGINAL_RUNTIME_CONFIRMED',
                    'reason_code':'PRIVATE_BACKUP_OR_RECEIPT_FAILED',
                    'printer_print_authorized':False,
                    'postprint_motion_authorized':False}
        raise TransactionRefused(record)

    # Re-read active printer state AFTER the private backup, BEFORE touching
    # a single live source byte. If the printer became busy, there is
    # nothing to restore and NO Klipper restart may be requested. This
    # explicitly prevents the previous test-path hazard: an idle check
    # that fails inside apply_new_sources would otherwise invoke a
    # destructive rollback/service restart while a new print was running.
    try:
        if before_apply is not None:
            before_apply()
    except Exception as exc:
        try:
            record=commit('PREAPPLY_REFUSED',
                          source_state='UNMODIFIED_BY_THIS_TRANSACTION',
                          runtime_state='ORIGINAL_RUNTIME_UNCHANGED',
                          reason_code=_reason(exc))
        except Exception:
            record={'phase':'PREAPPLY_REFUSED',
                    'source_state':'UNMODIFIED_BY_THIS_TRANSACTION',
                    'runtime_state':'ORIGINAL_RUNTIME_UNCHANGED',
                    'reason_code':'RECEIPT_WRITE_FAILED',
                    'printer_print_authorized':False,
                    'postprint_motion_authorized':False}
        raise TransactionRefused(record)

    try:
        commit('SOURCE_INSTALL_IN_PROGRESS',
               source_state='MAY_BE_PARTIAL',
               runtime_state='ORIGINAL_RUNTIME_CONFIRMED')
        apply_new_sources()
        commit('SOURCES_INSTALLED',
               source_state='NEW_SOURCE_VERIFIED')
        commit('SERVICE_START_REQUESTED',
               source_state='NEW_SOURCE_VERIFIED')
        restart_klipper()
        commit('VERIFY_NEW_RUNTIME',
               source_state='NEW_SOURCE_VERIFIED')
        verify_new_runtime()
        return commit('NEW_RUNTIME_VERIFIED',
                      source_state='NEW_SOURCE_VERIFIED',
                      runtime_state='NEW_RUNTIME_CONFIRMED')
    except Exception as original_error:
        primary_reason=_reason(original_error)
        try:
            commit('INSTALL_FAILED',
                   source_state='MAY_BE_PARTIAL',
                   reason_code=primary_reason)
            commit('RESTORE_ORIGINAL_SOURCES_IN_PROGRESS',
                   source_state='MAY_BE_PARTIAL',
                   reason_code=primary_reason)
        except Exception:
            # Cannot safely continue if the durable journal fails.
            raise TransactionRefused({
                'phase':'ORIGINAL_SOURCE_RESTORE_UNVERIFIED',
                'source_state':'MAY_BE_PARTIAL',
                'runtime_state':'UNVERIFIED',
                'reason_code':'RECEIPT_WRITE_FAILED',
                'printer_print_authorized':False,
                'postprint_motion_authorized':False,
            })
        try:
            restore_sources()
        except Exception as restore_error:
            result=commit('SOURCE_RESTORE_FAILED',
                          source_state='MAY_BE_PARTIAL',
                          reason_code=_reason(restore_error))
            raise TransactionRefused(result)
        try:
            verify_original_sources()
        except Exception as verify_error:
            result=commit('ORIGINAL_SOURCE_RESTORE_UNVERIFIED',
                          source_state='UNKNOWN',
                          reason_code=_reason(verify_error))
            raise TransactionRefused(result)
        # Persist the *fact* of restored originals BEFORE trying to start
        # Klipper again; PR40 conflated a failed restart with failed restore.
        commit('ORIGINAL_SOURCES_RESTORED',
               source_state='ORIGINAL_HASHES_VERIFIED',
               reason_code=primary_reason)
        try:
            commit('ORIGINAL_SERVICE_RESTART_REQUESTED',
                   source_state='ORIGINAL_HASHES_VERIFIED',
                   reason_code=primary_reason)
            restart_klipper()
            commit('ORIGINAL_RUNTIME_CHECK_REQUESTED',
                   source_state='ORIGINAL_HASHES_VERIFIED',
                   reason_code=primary_reason)
            verify_original_runtime()
        except Exception as restart_or_verify_error:
            result=commit('ORIGINAL_RUNTIME_NOT_VERIFIED',
                          source_state='ORIGINAL_HASHES_VERIFIED',
                          runtime_state='UNVERIFIED',
                          reason_code=_reason(restart_or_verify_error))
            raise TransactionRefused(result)
        result=commit('ORIGINAL_RUNTIME_VERIFIED',
                      source_state='ORIGINAL_HASHES_VERIFIED',
                      runtime_state='ORIGINAL_RUNTIME_CONFIRMED',
                      reason_code=primary_reason)
        raise TransactionRefused(result)
