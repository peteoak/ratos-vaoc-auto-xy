"""Source-only composition of PR45 + PR47 + verified Moonraker gates.

This is NOT a live installer or release. Service operations, Moonraker
snapshots and permission checks are ONLY injected callbacks. The module
itself cannot contact a printer, run sudo/systemctl, fetch code, move a
head, change offsets or send G-code.

A real deployment requires additional protections, including exclusive
maintenance/print-start lock around all source mutations: an idle status
snapshot alone cannot prevent a race with a newly started print.
"""
from auto_xy_postprint_install_transaction_rc16 import orchestrate
from auto_xy_postprint_file_adapter_rc16 import SourceTransaction
from auto_xy_postprint_pinned_sources_rc16 import validate_snapshot
from auto_xy_postprint_release_gate_rc16 import (
    preinstall, after_install, original_restored)


class CandidateOrchestrator:
    """Offline acceptance composition; no import-time side effects.

    status_snapshot() returns tuple (Moonraker status map, printer info
    result). permission_check() makes no changes. restart_action()
    is supplied by a fake service during offline tests ONLY.
    """
    def __init__(self,*,roots,raw_source_files,
                 status_snapshot,permission_check,restart_action):
        buffers,sha256=validate_snapshot(raw_source_files)
        self.file=SourceTransaction(roots,buffers,sha256)
        self.status_snapshot=status_snapshot
        self.permission_check=permission_check
        self.restart_action=restart_action
        self.last_preflight=None
        self.last_active=None

    def preflight(self):
        """Read-only complete startup and original source check."""
        runtime,info=self.status_snapshot()
        state=preinstall(runtime,info)
        checked=self.file.preflight()
        # A policy callback returning False/None/unknown is not proof of
        # permission to restart. Do not accept a merely nonthrowing query.
        if self.permission_check() is not True:
            raise RuntimeError('SERVICE_RESTART_CAPABILITY_NOT_PROVEN')
        self.last_preflight={'runtime':state['gate'],
                             'source':checked['status'],
                             'source_count':checked['count'],
                             'printer_print_authorized':False,
                             'postprint_motion_authorized':False}
        return dict(self.last_preflight)

    def _assert_original_before_write(self):
        # A stale earlier idle snapshot cannot justify a file replacement.
        # Nevertheless a production runtime lock is still outstanding.
        runtime,info=self.status_snapshot()
        preinstall(runtime,info)

    def _apply(self):
        # The read-only second idle check is executed by the pure
        # transaction's before_apply callback OUTSIDE its rollback/restart
        # recovery branch. Never restart Klipper on a busy-printer refusal.
        self.file.apply_new_sources()

    def _verify_new_runtime(self):
        self.file.verify_new_sources()
        runtime,info=self.status_snapshot()
        self.last_active=after_install(runtime,info)

    def _verify_original_runtime(self):
        self.file.verify_original_sources()
        runtime,info=self.status_snapshot()
        self.last_active=original_restored(runtime,info)

    def execute_offline_with_injected_service(self):
        """Drive transactions only where all callbacks are injected.

        Do NOT wire this function to a printer CLI before an exclusive
        maintenance/print lock + service lifecycle adapter is completed.
        """
        return orchestrate(
            prove_idle_and_restart_capability=self.preflight,
            backup_originals=self.file.backup_originals,
            apply_new_sources=self._apply,
            restart_klipper=self.restart_action,
            verify_new_runtime=self._verify_new_runtime,
            restore_sources=self.file.restore_sources,
            verify_original_sources=self.file.verify_original_sources,
            verify_original_runtime=self._verify_original_runtime,
            durable_receipt=self.file.durable_receipt,
            before_apply=self._assert_original_before_write)
