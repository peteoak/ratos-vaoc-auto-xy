"""RC16 M73 worker hotfix: exact-source backup, atomic patch and rollback.

All writes happen in disposable tempdirs. No actual Klipper, Mainsail,
Moonraker, machine motion, service restart or private owner offsets.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
FILE=ROOT/'scripts/rc16_postprint_m73_worker_hotfix.py'
spec=importlib.util.spec_from_file_location('m73_hotfix',FILE)
patcher=importlib.util.module_from_spec(spec)
spec.loader.exec_module(patcher)


class TransactionalM73PatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name)
        self.workers=root/'auto_xy/workers'
        self.workers.mkdir(parents=True)
        self.target=self.workers/'rc16_postprint_terminal_lab.py'
        self.backup=root/'private_backups'
        self.backup.mkdir()
        self.old=(ROOT/'src/tools/rc16_postprint_terminal_lab.py').read_bytes()
        self.new=(ROOT/'src/tools/rc16_postprint_terminal_m73_rc16.py').read_bytes()
        self.assertEqual(patcher.blob(self.old),patcher.OLD_BLOB)
        self.assertEqual(patcher.blob(self.new),patcher.NEW_BLOB)
        self.target.write_bytes(self.old)
        self.prev_target=patcher.TARGET
        self.prev_backup=patcher.BACKUP_ROOT
        patcher.TARGET=self.target
        patcher.BACKUP_ROOT=self.backup
        self.addCleanup(setattr,patcher,'TARGET',self.prev_target)
        self.addCleanup(setattr,patcher,'BACKUP_ROOT',self.prev_backup)
        self.real_status=patcher.status
        self.status_patch=patch.object(
            patcher,'status',return_value={
                'status':'IDLE_POSTPRINT_DISARMED_GUARDS_VERIFIED'})
        self.source_patch=patch.object(patcher,'candidate',return_value=self.new)
        self.status_patch.start()
        self.source_patch.start()
        self.addCleanup(self.status_patch.stop)
        self.addCleanup(self.source_patch.stop)

    def test_read_only_check(self):
        state=patcher.check()
        self.assertEqual(state['status'],'READY_FOR_M73_WORKER_PATCH')
        self.assertFalse(state['changes_made'])
        self.assertEqual(self.target.read_bytes(),self.old)
        self.assertEqual(list(self.backup.iterdir()),[])

    def test_complete_patch_never_restarts_klipper_and_rollback(self):
        result=patcher.install()
        self.assertEqual(result['status'],'M73_WORKER_PATCH_INSTALLED')
        self.assertFalse(result['klipper_restart_required'])
        self.assertFalse(result['postprint_motion_tested'])
        self.assertEqual(self.target.read_bytes(),self.new)
        receipt=Path(result['receipt'])
        self.assertEqual(receipt.stat().st_mode & 0o777,0o600)
        self.assertEqual(receipt.parent.stat().st_mode & 0o777,0o700)
        meta=json.loads(receipt.read_bytes())
        self.assertEqual(meta['old_blob'],patcher.OLD_BLOB)
        self.assertEqual(meta['new_blob'],patcher.NEW_BLOB)
        self.assertNotIn('password',json.dumps(meta))
        self.assertEqual(patcher.check()['status'],
                         'M73_WORKER_PATCH_ALREADY_PRESENT')
        state=patcher.restore(receipt)
        self.assertEqual(state['status'],'ORIGINAL_WORKER_RESTORED')
        self.assertEqual(self.target.read_bytes(),self.old)
        self.assertEqual(json.loads(receipt.read_text())['phase'],
                         'ORIGINAL_WORKER_RESTORED')

    def test_denied_runtime_status_refuses_before_creating_backup(self):
        with patch.object(patcher,'status',
                          side_effect=patcher.Refused('POSTPRINT_NOT_DISARMED')):
            with self.assertRaises(patcher.Refused):
                patcher.install()
        self.assertEqual(self.target.read_bytes(),self.old)
        self.assertEqual(list(self.backup.iterdir()),[])

    def test_unknown_or_edited_worker_refuses_before_writes(self):
        self.target.write_bytes(b'owner custom code')
        with self.assertRaisesRegex(patcher.Refused,
                                    'UNRECOGNISED_INSTALLED_WORKER'):
            patcher.install()
        self.assertEqual(self.target.read_bytes(),b'owner custom code')

    def test_private_backup_can_restore_interrupted_phase(self):
        result=patcher.install()
        receipt=Path(result['receipt'])
        data=json.loads(receipt.read_text())
        data['phase']='BACKUP_COMPLETE'  # killed after atomic rename
        receipt.write_text(json.dumps(data))
        restored=patcher.restore(receipt)
        self.assertEqual(restored['status'],'ORIGINAL_WORKER_RESTORED')
        self.assertEqual(self.target.read_bytes(),self.old)

    def test_rollback_refuses_owner_change(self):
        result=patcher.install()
        receipt=result['receipt']
        self.target.write_bytes(b'owner changed the worker')
        with self.assertRaisesRegex(
                patcher.Refused,'OWNER_EDIT_OR_UNKNOWN_WORKER_REFUSE_ROLLBACK'):
            patcher.restore(receipt)
        self.assertEqual(self.target.read_bytes(),b'owner changed the worker')

    def test_rollback_refuses_corrupted_private_backup(self):
        result=patcher.install()
        receipt=Path(result['receipt'])
        (receipt.parent/'original_worker.py').write_bytes(b'garbage')
        with self.assertRaisesRegex(
                patcher.Refused,'PRIVATE_ORIGINAL_BACKUP_MISMATCH'):
            patcher.restore(receipt)
        self.assertEqual(self.target.read_bytes(),self.new)

    def test_rollback_refuses_unrelated_receipt(self):
        result=patcher.install()
        with self.assertRaisesRegex(patcher.Refused,
                                    'UNTRUSTED_RECEIPT_LOCATION'):
            patcher.restore(self.target)
        self.assertEqual(self.target.read_bytes(),self.new)

    def test_duplicate_install_refuses_without_extra_backup(self):
        patcher.install()
        count=len(list(self.backup.iterdir()))
        with self.assertRaisesRegex(patcher.Refused,
                                    'WORKER_ALREADY_PATCHED'):
            patcher.install()
        self.assertEqual(len(list(self.backup.iterdir())),count)

    def test_actual_readonly_moonraker_gate_accepts_only_idle_next_off(self):
        import test_rc16_postprint_runtime_release_gate as fixture
        runtime,info=fixture.healthy(postprint=True)
        def fake_get(url):
            if url.endswith('/printer/info'):
                return {'result':info}
            if '?auto_xy_postprint_rc16' in url:
                return {'result':{'status':{
                    'auto_xy_postprint_rc16':
                        runtime['auto_xy_postprint_rc16']}}}
            return {'result':{'status':runtime}}
        with patch.object(patcher,'get_json',side_effect=fake_get):
            result=self.real_status()
        self.assertEqual(result['status'],
                         'IDLE_POSTPRINT_DISARMED_GUARDS_VERIFIED')
        self.assertFalse(result['print_authorized'])
        runtime['auto_xy_postprint_rc16']['next_print_armed']=True
        with patch.object(patcher,'get_json',side_effect=fake_get):
            with self.assertRaisesRegex(
                    patcher.Refused,'POSTPRINT_NOT_DISARMED_OR_GUARDED'):
                self.real_status()

    def test_live_status_known_print_and_vaoc_active_refuse(self):
        import test_rc16_postprint_runtime_release_gate as fixture
        runtime,info=fixture.healthy(postprint=True)
        def fake_get(url):
            if url.endswith('/printer/info'):
                return {'result':info}
            if '?auto_xy_postprint_rc16' in url:
                return {'result':{'status':{
                    'auto_xy_postprint_rc16':
                        runtime['auto_xy_postprint_rc16']}}}
            return {'result':{'status':runtime}}
        with patch.object(patcher,'get_json',side_effect=fake_get):
            runtime['print_stats']['state']='printing'
            with self.assertRaisesRegex(patcher.Refused,'PRINT_JOB_ACTIVE'):
                self.real_status()
            runtime['print_stats']['state']='complete'
            runtime['gcode_macro _VAOC']['is_started']=True
            with self.assertRaisesRegex(patcher.Refused,'NATIVE_VAOC_ACTIVE'):
                self.real_status()
    def test_source_and_receipt_preserve_no_offset_changes(self):
        owner=self.workers/'saved_variables.cfg'
        owner.write_bytes(b'PRIVATE_ORIGINAL_CALIBRATION=preserved')
        before=owner.read_bytes()
        patcher.install()
        self.assertEqual(owner.read_bytes(),before)


if __name__=='__main__':
    unittest.main()
