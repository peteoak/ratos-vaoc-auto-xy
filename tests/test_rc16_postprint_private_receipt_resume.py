"""Receipt-based recovery of interrupted exact-source PostPrint install.

Real source bytes are installed only in disposable tempdirs. No printer.
"""
import json
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
sys.path.insert(0,str(ROOT/'tests'))
import auto_xy_postprint_file_adapter_rc16 as fs
import test_rc16_postprint_file_adapter_transaction as fixture


class RecoveryAfterProcessExit(unittest.TestCase):
    def setUp(self):
        self.fixture=fixture.ActualFileAdapterTests('test_python39_source')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.old=self.fixture.adapter
        self.old.preflight()
        self.old.backup_originals()
        self.old.apply_new_sources()
        self.receipt=self.old.backup/'phase_receipt.json'
        self.old.durable_receipt(
            'SOURCE_INSTALL_IN_PROGRESS',
            {'phase':'SOURCE_INSTALL_IN_PROGRESS',
             'source_state':'MAY_BE_PARTIAL','runtime_state':'UNVERIFIED',
             'reason_code':'','printer_print_authorized':False,
             'postprint_motion_authorized':False})

    def fresh(self, source=None):
        sources=self.old.payload if source is None else source
        return fs.SourceTransaction(self.fixture.roots,sources,
                                   {k:fs.sha(v) for k,v in sources.items()})

    def test_new_process_restores_original_code_config_and_modes(self):
        restored=self.fresh()
        r=restored.resume_private_backup(self.receipt)
        self.assertEqual(r['status'],'PRIVATE_ORIGINALS_VERIFIED_FOR_RECOVERY')
        self.assertTrue(restored.link().is_symlink())
        restored.restore_sources()
        self.assertEqual(self.fixture.cfg.read_bytes(),self.fixture.original_cfg)
        self.assertEqual(self.fixture.owner_secret.read_bytes(),
                         b'PRIVATE XY OFFSETS DO NOT TOUCH')
        restored.verify_original_sources()
        self.assertFalse(restored.link().exists())

    def test_mismatching_new_revision_rejected_without_writes(self):
        sources=dict(self.old.payload)
        name='klipper/auto_xy_postprint_rc16.py'
        sources[name]=sources[name]+b'# unrelated revision'
        other=self.fresh(sources)
        before=self.fixture.cfg.read_bytes()
        with self.assertRaisesRegex(fs.Refused,'BACKUP_FOR_DIFFERENT_RELEASE'):
            other.resume_private_backup(self.receipt)
        self.assertEqual(self.fixture.cfg.read_bytes(),before)

    def test_missing_private_original_source_snapshot_refuses(self):
        (self.old.backup/self.old.entries['config/printer.cfg']['backup']).unlink()
        other=self.fresh()
        before=self.fixture.cfg.read_bytes()
        with self.assertRaises(FileNotFoundError):
            other.resume_private_backup(self.receipt)
        self.assertEqual(self.fixture.cfg.read_bytes(),before)

    def test_out_of_root_receipt_path_refused(self):
        other=self.fresh()
        with self.assertRaisesRegex(fs.Refused,'UNTRUSTED_PRIVATE_RECEIPT_PATH'):
            other.resume_private_backup(
                self.fixture.roots['config']/'phase_receipt.json')

    def test_owner_edit_after_resume_not_overwritten(self):
        other=self.fresh()
        other.resume_private_backup(self.receipt)
        path=self.fixture.dest('klipper/auto_xy_postprint_rc16.py')
        path.write_bytes(b'USER_EDIT_NOT_INSTALLER')
        with self.assertRaisesRegex(fs.Refused,
                                    'OWNER_EDIT_OR_UNKNOWN_FILE_REFUSE_ROLLBACK'):
            other.restore_sources()
        self.assertEqual(path.read_bytes(),b'USER_EDIT_NOT_INSTALLER')


if __name__=='__main__':unittest.main()
