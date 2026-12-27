"""Fault injection for the source-only RC16 postprint installation transaction.

This uses a strict callback ledger, not Klipper, sudo, Moonraker, or any
actual user file. No printer can be modified by these tests.
"""
import ast
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

SOURCE=Path(__file__).resolve().parents[1]/'src/auto_xy_postprint_install_transaction_rc16.py'
spec=importlib.util.spec_from_file_location('postprint_tx',SOURCE)
tx=importlib.util.module_from_spec(spec)
spec.loader.exec_module(tx)


class FakeTransactionalActions:
    def __init__(self,fail=None):
        self.fail=fail
        self.calls=[]
        self.states=[]
        self.restart_calls=0
        self.sources='original'
        self.original_backup_valid=False
        self.runtime='original'

    def act(self,name):
        self.calls.append(name)
        if name==self.fail or (
                isinstance(self.fail,(set,list,tuple)) and name in self.fail):
            raise RuntimeError('SENSITIVE_ERROR_DATA secret_token=NEVER_SHOW')

    def precheck(self):
        self.act('precheck')

    def backup(self):
        self.act('backup')
        self.original_backup_valid=True

    def apply(self):
        self.act('apply')
        self.sources='new'

    def restart(self):
        self.restart_calls+=1
        self.act('restart_%d'%self.restart_calls)
        self.runtime=self.sources

    def verify_new(self):
        self.act('verify_new')
        if self.runtime!='new':raise RuntimeError('unloaded addon')

    def restore(self):
        self.act('restore')
        if not self.original_backup_valid:
            raise RuntimeError('Backup not valid')
        self.sources='original'

    def verify_originals(self):
        self.act('verify_originals')
        if self.sources!='original':
            raise RuntimeError('source hashes differ')

    def verify_original_runtime(self):
        self.act('verify_original_runtime')
        if self.runtime!='original':
            raise RuntimeError('original runtime missing')

    def journal(self,phase,record):
        self.calls.append('receipt_'+phase)
        if self.fail=='receipt_'+phase or (
                isinstance(self.fail,(set,list,tuple))
                and 'receipt_'+phase in self.fail):
            raise OSError('PRIVATE_DURABLE_RECEIPT_ERROR')
        self.states.append(dict(record))

    def run(self,*,before_apply=None):
        return tx.orchestrate(
            prove_idle_and_restart_capability=self.precheck,
            backup_originals=self.backup,
            apply_new_sources=self.apply,
            restart_klipper=self.restart,
            verify_new_runtime=self.verify_new,
            restore_sources=self.restore,
            verify_original_sources=self.verify_originals,
            verify_original_runtime=self.verify_original_runtime,
            durable_receipt=self.journal,
            before_apply=before_apply)


class InstallerRefused(RuntimeError):
    """Match the real (separately bundled) CLI error type by exact name."""


class RestartPhaseDiagnostics(unittest.TestCase):
    def test_allowlisted_nonzero_restart_return_code_survives_into_receipt(self):
        self.assertEqual(
            tx._reason(InstallerRefused('KLIPPER_RESTART_NONZERO_EXIT_1')),
            'KLIPPER_RESTART_NONZERO_EXIT_1')

    def test_restart_timeout_produces_distinct_safe_code(self):
        self.assertEqual(
            tx._reason(InstallerRefused('KLIPPER_RESTART_TIMEOUT')),
            'KLIPPER_RESTART_TIMEOUT')

    def test_restart_oserror_produces_distinct_safe_code(self):
        self.assertEqual(
            tx._reason(InstallerRefused('KLIPPER_RESTART_OSERROR')),
            'KLIPPER_RESTART_OSERROR')

    def test_unreviewed_restart_message_never_leaks_secrets(self):
        secret='PASSWORD_private_camera_url=/home/pi/printer.cfg'
        self.assertEqual(tx._reason(InstallerRefused(secret)), 'InstallerRefused')
        self.assertEqual(
            tx._reason(InstallerRefused('KLIPPER_RESTART_NONZERO_EXIT_1 '+secret)),
            'InstallerRefused')

    def test_primary_and_original_service_failures_have_independent_receipts(self):
        f=FakeTransactionalActions()
        def fail_restart():
            f.restart_calls+=1
            if f.restart_calls==1:
                raise InstallerRefused('KLIPPER_RESTART_NONZERO_EXIT_1')
            raise InstallerRefused('KLIPPER_RESTART_TIMEOUT')
        with self.assertRaises(tx.TransactionRefused) as caught:
            tx.orchestrate(
                prove_idle_and_restart_capability=f.precheck,
                backup_originals=f.backup,
                apply_new_sources=f.apply,
                restart_klipper=fail_restart,
                verify_new_runtime=f.verify_new,
                restore_sources=f.restore,
                verify_original_sources=f.verify_originals,
                verify_original_runtime=f.verify_original_runtime,
                durable_receipt=f.journal)
        self.assertEqual(caught.exception.result['phase'],
                         'ORIGINAL_RUNTIME_NOT_VERIFIED')
        self.assertEqual(caught.exception.result['reason_code'],
                         'KLIPPER_RESTART_TIMEOUT')
        source_failures=[r for r in f.states if r['phase']=='INSTALL_FAILED']
        self.assertEqual(source_failures[0]['reason_code'],
                         'KLIPPER_RESTART_NONZERO_EXIT_1')
        self.assertIn('ORIGINAL_SOURCES_RESTORED',
                      [r['phase'] for r in f.states])


class TransactionAcceptance(unittest.TestCase):
    def test_python39_grammar(self):
        self.assertTrue(ast.parse(SOURCE.read_text(),feature_version=(3,9)).body)

    def test_success_requires_new_runtime_verification_after_restart(self):
        f=FakeTransactionalActions()
        result=f.run()
        self.assertEqual(result['phase'],'NEW_RUNTIME_VERIFIED')
        self.assertEqual(result['runtime_state'],'NEW_RUNTIME_CONFIRMED')
        self.assertEqual(f.restart_calls,1)
        self.assertEqual(f.sources,'new')
        self.assertEqual(f.runtime,'new')
        self.assertEqual(f.states[-1]['phase'],'NEW_RUNTIME_VERIFIED')
        self.assertNotIn('restore',f.calls)
        self.assertFalse(result['printer_print_authorized'])
        self.assertFalse(result['postprint_motion_authorized'])

    def test_preapply_busy_refusal_after_backup_does_not_touch_source_or_service(self):
        f=FakeTransactionalActions()
        def busy():
            f.act('preapply')
            raise RuntimeError('PRINTER_STARTED_NEW_PRINT')
        with self.assertRaises(tx.TransactionRefused) as caught:
            f.run(before_apply=busy)
        self.assertEqual(caught.exception.result['phase'],'PREAPPLY_REFUSED')
        self.assertEqual(caught.exception.result['source_state'],
                         'UNMODIFIED_BY_THIS_TRANSACTION')
        self.assertTrue(f.original_backup_valid)
        self.assertEqual(f.sources,'original')
        self.assertEqual(f.restart_calls,0)
        self.assertNotIn('apply',f.calls)
        self.assertNotIn('restore',f.calls)
        self.assertIn('receipt_PREAPPLY_REFUSED',f.calls)
        self.assertNotIn('PRINTER_STARTED_NEW_PRINT',str(caught.exception))

    def test_preapply_receipt_fails_still_refuses_without_service_actions(self):
        f=FakeTransactionalActions(fail='receipt_PREAPPLY_REFUSED')
        def busy():raise RuntimeError('PRIVATE_PRINTER_BUSY')
        with self.assertRaises(tx.TransactionRefused) as caught:
            f.run(before_apply=busy)
        self.assertEqual(caught.exception.result['phase'],'PREAPPLY_REFUSED')
        self.assertEqual(caught.exception.result['reason_code'],
                         'RECEIPT_WRITE_FAILED')
        self.assertEqual(f.restart_calls,0)
        self.assertEqual(f.sources,'original')

    def test_positive_preapply_gate_is_called_before_first_source_write(self):
        f=FakeTransactionalActions()
        def check():f.calls.append('preapply')
        result=f.run(before_apply=check)
        self.assertEqual(result['phase'],'NEW_RUNTIME_VERIFIED')
        self.assertLess(f.calls.index('preapply'),f.calls.index('apply'))
        self.assertEqual(f.restart_calls,1)

    def test_precheck_blocks_every_backup_write_and_service_restart(self):
        f=FakeTransactionalActions(fail='precheck')
        with self.assertRaises(tx.TransactionRefused) as cm:f.run()
        self.assertEqual(cm.exception.result['phase'],'PRECHECK')
        self.assertEqual(f.calls,['precheck'])
        self.assertFalse(f.original_backup_valid)
        self.assertEqual(f.restart_calls,0)
        self.assertEqual(f.sources,'original')

    def test_backup_failure_never_applies_or_restarts(self):
        f=FakeTransactionalActions(fail='backup')
        with self.assertRaises(tx.TransactionRefused) as cm:f.run()
        self.assertEqual(cm.exception.result['phase'],'BACKUP_FAILED')
        self.assertNotIn('apply',f.calls)
        self.assertEqual(f.restart_calls,0)
        self.assertEqual(f.sources,'original')

    def test_initial_persisted_receipt_failure_blocks_source_change(self):
        f=FakeTransactionalActions(fail='receipt_BACKUP_COMPLETE')
        with self.assertRaises(tx.TransactionRefused) as cm:f.run()
        self.assertEqual(cm.exception.result['phase'],'BACKUP_FAILED')
        self.assertEqual(f.sources,'original')
        self.assertEqual(f.restart_calls,0)
        self.assertNotIn('apply',f.calls)

    def test_source_apply_failure_restores_and_reevaluates_original_runtime(self):
        f=FakeTransactionalActions(fail='apply')
        with self.assertRaises(tx.TransactionRefused) as cm:f.run()
        self.assertEqual(cm.exception.result['phase'],'ORIGINAL_RUNTIME_VERIFIED')
        self.assertEqual(cm.exception.result['source_state'],'ORIGINAL_HASHES_VERIFIED')
        self.assertEqual(f.sources,'original')
        self.assertEqual(f.runtime,'original')
        self.assertEqual(f.restart_calls,1)
        self.assertLess(f.calls.index('receipt_ORIGINAL_SOURCES_RESTORED'),
                        f.calls.index('restart_1'))

    def test_failed_first_klipper_restart_does_not_misreport_restored_source(self):
        f=FakeTransactionalActions(fail='restart_1')
        with self.assertRaises(tx.TransactionRefused) as cm:f.run()
        self.assertEqual(cm.exception.result['phase'],'ORIGINAL_RUNTIME_VERIFIED')
        self.assertEqual(f.sources,'original')
        self.assertEqual(f.runtime,'original')
        self.assertEqual(f.restart_calls,2)
        self.assertIn('receipt_ORIGINAL_SOURCES_RESTORED',f.calls)

    def test_failed_second_restart_preserves_source_restored_receipt(self):
        f=FakeTransactionalActions(fail={'restart_1','restart_2'})
        with self.assertRaises(tx.TransactionRefused) as cm:f.run()
        result=cm.exception.result
        self.assertEqual(result['phase'],'ORIGINAL_RUNTIME_NOT_VERIFIED')
        self.assertEqual(result['source_state'],'ORIGINAL_HASHES_VERIFIED')
        self.assertEqual(result['runtime_state'],'UNVERIFIED')
        self.assertEqual(f.sources,'original')
        # Both service restarts failed, so the running Klipper image is
        # unknowable to the transaction. The fake keeps its old in-memory
        # value; only a real runtime verification can establish safety.
        self.assertEqual(f.runtime,'original')
        names=[record['phase'] for record in f.states]
        self.assertIn('ORIGINAL_SOURCES_RESTORED',names)
        self.assertLess(names.index('ORIGINAL_SOURCES_RESTORED'),
                        names.index('ORIGINAL_RUNTIME_NOT_VERIFIED'))

    def test_original_runtime_status_failure_not_called_rollback_failure(self):
        f=FakeTransactionalActions(fail={'restart_1','verify_original_runtime'})
        with self.assertRaises(tx.TransactionRefused) as cm:f.run()
        self.assertEqual(cm.exception.result['phase'],'ORIGINAL_RUNTIME_NOT_VERIFIED')
        self.assertEqual(cm.exception.result['source_state'],'ORIGINAL_HASHES_VERIFIED')
        self.assertEqual(f.sources,'original')
        self.assertEqual(f.restart_calls,2)

    def test_restore_failure_is_explicit_and_cannot_claim_original_hashes(self):
        f=FakeTransactionalActions(fail={'restart_1','restore'})
        with self.assertRaises(tx.TransactionRefused) as cm:f.run()
        result=cm.exception.result
        self.assertEqual(result['phase'],'SOURCE_RESTORE_FAILED')
        self.assertEqual(result['source_state'],'MAY_BE_PARTIAL')
        self.assertNotIn('receipt_ORIGINAL_SOURCES_RESTORED',f.calls)
        self.assertEqual(f.restart_calls,1)
        self.assertEqual(f.sources,'new')

    def test_restore_hash_verification_failure_is_explicit(self):
        f=FakeTransactionalActions(fail={'restart_1','verify_originals'})
        with self.assertRaises(tx.TransactionRefused) as cm:f.run()
        self.assertEqual(cm.exception.result['phase'],
                         'ORIGINAL_SOURCE_RESTORE_UNVERIFIED')
        self.assertEqual(cm.exception.result['source_state'],'UNKNOWN')
        self.assertNotIn('restart_2',f.calls)

    def test_journal_failure_during_recovery_prevents_subsequent_writes(self):
        f=FakeTransactionalActions(fail={'restart_1','receipt_INSTALL_FAILED'})
        with self.assertRaises(tx.TransactionRefused) as cm:f.run()
        self.assertEqual(cm.exception.result['phase'],
                         'ORIGINAL_SOURCE_RESTORE_UNVERIFIED')
        self.assertEqual(cm.exception.result['reason_code'],
                         'RECEIPT_WRITE_FAILED')
        self.assertNotIn('restore',f.calls)
        self.assertEqual(f.restart_calls,1)

    def test_journal_phase_causes_no_credentials_or_private_paths_to_leak(self):
        f=FakeTransactionalActions(fail='restart_1')
        try:f.run()
        except tx.TransactionRefused:pass
        dump=json.dumps(f.states)
        self.assertNotIn('NEVER_SHOW',dump)
        self.assertNotIn('secret_token',dump)
        for entry in f.states:
            self.assertFalse(entry['postprint_motion_authorized'])
            self.assertFalse(entry['printer_print_authorized'])

    def test_trust_not_claimed_from_preflight_only(self):
        f=FakeTransactionalActions(fail='backup')
        with self.assertRaises(tx.TransactionRefused):
            f.run()
        self.assertEqual(f.states[0]['phase'],'READ_ONLY_PREFLIGHT_PASS')
        self.assertNotEqual(f.states[-1]['phase'],'NEW_RUNTIME_VERIFIED')


if __name__=='__main__':
    unittest.main()
