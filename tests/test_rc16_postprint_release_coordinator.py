"""End-to-end source-only postprint candidate: real files, fake service.

The actual canonical original/pinned source bytes are installed into a
throwaway fixture. CandidateOrchestrator composes the real PR45 durable
state machine + PR47 file adapter + strict release gates. Klipper is a
pure fake Moonraker snapshot with injected service restart outcomes.
No live printer, sudo, camera, G-code, network or offset interaction.
"""
import ast
import json
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
sys.path.insert(0,str(ROOT/'tests'))
import auto_xy_postprint_pinned_sources_rc16 as pins
import auto_xy_postprint_release_coordinator_rc16 as coordinator
import auto_xy_postprint_install_transaction_rc16 as transaction
import test_rc16_postprint_file_adapter_transaction as fixture
import test_rc16_postprint_runtime_release_gate as gate_fixture


class SourceOnlyCoordinatorAcceptance(unittest.TestCase):
    def setUp(self):
        # Uses exact private original source fixture already covered by
        # real-file backup/rollback regression. Cleanup is owned here.
        self.fi=fixture.ActualFileAdapterTests('test_python39_source')
        self.fi.setUp()
        self.addCleanup(self.fi.doCleanups)
        self.state='original'
        self.restart_calls=0
        self.snapshot_calls=0
        self.fail_policy=False
        self.fail_restart_numbers=set()
        self.fail_new_runtime=False
        self.fail_restored_runtime=False
        self.busy_on_second_snapshot=False
        self.calls=[]
        raw={path:(ROOT/path).read_bytes() for path in pins.SOURCES}
        self.agent=coordinator.CandidateOrchestrator(
            roots=self.fi.roots,
            raw_source_files=raw,
            status_snapshot=self.snapshot,
            permission_check=self.policy,
            restart_action=self.restart)

    def snapshot(self):
        self.snapshot_calls+=1
        post=self.state=='new'
        r,info=gate_fixture.healthy(postprint=post)
        if self.busy_on_second_snapshot and self.snapshot_calls==2:
            r['print_stats']['state']='printing'
        if post and self.fail_new_runtime:
            r['auto_xy_postprint_rc16']['cancel_entry_guard_healthy']=False
        if self.fail_restored_runtime and self.restart_calls>=2:
            r['auto_xy_ratos_handoff_rc16']['sd_api_guarded']=False
        return r,info

    def policy(self):
        self.calls.append('permission_query')
        if self.fail_policy:raise PermissionError('NO_PRIVILEGE_USER_SECRET')
        return True

    def restart(self):
        self.restart_calls+=1
        self.calls.append('restart_%d'%self.restart_calls)
        if self.restart_calls in self.fail_restart_numbers:
            raise RuntimeError('NO_PRIVATE_SERVICE_ERROR_TEXT_IN_RECEIPT')
        # A service restart loads the actual verified source tree.
        self.state='new' if self.agent.file.link().is_symlink() else 'original'

    def execute_candidate(self):
        return self.agent.execute_offline_with_injected_service()

    def test_py39(self):
        path=ROOT/'src/auto_xy_postprint_release_coordinator_rc16.py'
        self.assertTrue(ast.parse(path.read_text(),feature_version=(3,9)).body)

    def test_original_read_only_preflight_creates_no_backup(self):
        result=self.agent.preflight()
        self.assertEqual(result['runtime'],'ORIGINAL_RC16_IDLE_READY')
        self.assertEqual(result['source_count'],5)
        self.assertEqual(self.restart_calls,0)
        self.assertFalse(self.fi.roots['backups'].exists())
        self.assertEqual(self.fi.cfg.read_bytes(),self.fi.original_cfg)

    def test_real_temp_file_full_install_verified_active_default_off(self):
        done=self.execute_candidate()
        self.assertEqual(done['phase'],'NEW_RUNTIME_VERIFIED')
        self.assertEqual(self.agent.last_active['gate'],
                         'POSTPRINT_RUNTIME_GUARDS_VERIFIED')
        self.assertFalse(self.agent.last_active['next_print_armed'])
        self.assertFalse(done['printer_print_authorized'])
        self.assertEqual(self.restart_calls,1)
        self.assertEqual(self.state,'new')
        self.agent.file.verify_new_sources()
        self.assertEqual(self.fi.owner_secret.read_bytes(),
                         b'PRIVATE XY OFFSETS DO NOT TOUCH')

    def test_service_permission_denied_before_backup_or_source_mutation(self):
        self.fail_policy=True
        with self.assertRaises(transaction.TransactionRefused) as caught:
            self.execute_candidate()
        self.assertEqual(caught.exception.result['phase'],'PRECHECK')
        self.assertEqual(self.restart_calls,0)
        self.assertFalse(self.fi.roots['backups'].exists())
        self.assertEqual(self.fi.cfg.read_bytes(),self.fi.original_cfg)

    def test_policy_callback_that_returns_false_does_not_authorize_write(self):
        self.agent.permission_check=lambda:False
        with self.assertRaises(transaction.TransactionRefused) as caught:
            self.execute_candidate()
        self.assertEqual(caught.exception.result['phase'],'PRECHECK')
        self.assertEqual(self.restart_calls,0)
        self.assertFalse(self.fi.roots['backups'].exists())

    def test_new_print_starts_after_backup_prewrite_gate_aborts_no_restart(self):
        self.busy_on_second_snapshot=True
        with self.assertRaises(transaction.TransactionRefused) as caught:
            self.execute_candidate()
        self.assertEqual(caught.exception.result['phase'],'PREAPPLY_REFUSED')
        self.assertEqual(caught.exception.result['source_state'],
                         'UNMODIFIED_BY_THIS_TRANSACTION')
        self.assertEqual(self.restart_calls,0)
        self.assertEqual(self.fi.cfg.read_bytes(),self.fi.original_cfg)
        self.agent.file.preapply()
        self.assertFalse(self.agent.file.link().is_symlink())
        self.assertEqual(self.fi.owner_secret.read_bytes(),
                         b'PRIVATE XY OFFSETS DO NOT TOUCH')

    def test_klipper_ready_but_cancel_guard_missing_forces_rollback(self):
        self.fail_new_runtime=True
        with self.assertRaises(transaction.TransactionRefused) as caught:
            self.execute_candidate()
        self.assertEqual(caught.exception.result['phase'],
                         'ORIGINAL_RUNTIME_VERIFIED')
        self.assertEqual(self.state,'original')
        self.assertEqual(self.restart_calls,2)
        self.agent.file.verify_original_sources()
        self.assertEqual(self.fi.cfg.read_bytes(),self.fi.original_cfg)
        self.assertFalse(self.agent.file.link().is_symlink())

    def test_first_restart_failure_exact_source_restore(self):
        self.fail_restart_numbers={1}
        with self.assertRaises(transaction.TransactionRefused) as caught:
            self.execute_candidate()
        self.assertEqual(caught.exception.result['phase'],
                         'ORIGINAL_RUNTIME_VERIFIED')
        self.assertEqual(self.restart_calls,2)
        self.agent.file.verify_original_sources()
        self.assertEqual(self.state,'original')

    def test_both_service_restarts_fail_but_original_source_proven(self):
        self.fail_restart_numbers={1,2}
        with self.assertRaises(transaction.TransactionRefused) as caught:
            self.execute_candidate()
        outcome=caught.exception.result
        self.assertEqual(outcome['phase'],'ORIGINAL_RUNTIME_NOT_VERIFIED')
        self.assertEqual(outcome['source_state'],'ORIGINAL_HASHES_VERIFIED')
        self.assertEqual(outcome['runtime_state'],'UNVERIFIED')
        self.agent.file.verify_original_sources()
        private=json.loads((self.agent.file.backup/'phase_receipt.json').read_text())
        phases=[r['phase'] for r in private['phases']]
        self.assertIn('ORIGINAL_SOURCES_RESTORED',phases)
        self.assertLess(phases.index('ORIGINAL_SOURCES_RESTORED'),
                        phases.index('ORIGINAL_RUNTIME_NOT_VERIFIED'))
        self.assertNotIn('NO_PRIVATE_SERVICE_ERROR_TEXT',json.dumps(private))

    def test_failed_original_runtime_gate_not_called_source_restore_failure(self):
        self.fail_new_runtime=True
        self.fail_restored_runtime=True
        with self.assertRaises(transaction.TransactionRefused) as caught:
            self.execute_candidate()
        self.assertEqual(caught.exception.result['phase'],
                         'ORIGINAL_RUNTIME_NOT_VERIFIED')
        self.agent.file.verify_original_sources()
        self.assertEqual(self.restart_calls,2)

    def test_unknown_original_handoff_refuses_before_source_or_backup(self):
        self.fi.dest('klipper/auto_xy_ratos_handoff_rc16.py').write_bytes(
            b'local unreviewed handoff')
        with self.assertRaises(transaction.TransactionRefused) as caught:
            self.execute_candidate()
        self.assertEqual(caught.exception.result['phase'],'PRECHECK')
        self.assertFalse(self.fi.roots['backups'].exists())
        self.assertEqual(self.restart_calls,0)

    def test_synthetic_runtime_snapshot_failure_fails_closed_without_writes(self):
        def unavailable():
            raise TimeoutError('PRIVATE_LOCAL_HOST_URL_WITH_TOKEN')
        self.agent.status_snapshot=unavailable
        with self.assertRaises(transaction.TransactionRefused) as caught:
            self.execute_candidate()
        self.assertEqual(caught.exception.result['phase'],'PRECHECK')
        self.assertEqual(self.restart_calls,0)
        self.assertFalse(self.fi.roots['backups'].exists())
        self.assertNotIn('PRIVATE_',str(caught.exception))

    def test_no_raw_camera_or_user_offset_values_in_phase_receipt(self):
        self.fail_new_runtime=True
        with self.assertRaises(transaction.TransactionRefused):
            self.execute_candidate()
        report=(self.agent.file.backup/'phase_receipt.json').read_text()
        self.assertNotIn('PRIVATE XY OFFSETS',report)
        self.assertNotIn('camera',report.lower())
        self.assertNotIn('printer.cfg',report)
        self.assertIn('ORIGINAL_SOURCES_RESTORED',report)


if __name__=='__main__':
    unittest.main()
