"""Tests for strictly read-only failed postprint install receipt inspection."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location(
    'rc16_failed_postprint_audit',
    ROOT/'scripts/rc16_postprint_failed_install_audit.py')
audit=importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


class FailedInstallForensics(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name)
        self.auto=root/'auto_xy'
        self.config=root/'printer_data/config'
        self.extras=root/'klipper/klippy/extras'
        self.backups=root/'private_backups'
        for v in (self.auto,self.config,self.extras,self.backups):
            v.mkdir(parents=True)
        self.path=self.backups/'20261222T223740-56390731516e'
        self.path.mkdir()
        self.patches=[
            patch.object(audit,'BACKUP_ROOT',self.backups),
            patch.object(audit,'AUTO_ROOT',self.auto),
            patch.object(audit,'CONF_ROOT',self.config),
            patch.object(audit,'EXTRA_ROOT',self.extras),
            patch.object(audit,'EXPECTED_LINK',self.extras/'auto_xy_postprint_rc16.py'),
            patch.object(audit,'EXPECTED_LINK_TARGET',str(self.auto/'klipper/auto_xy_postprint_rc16.py')),
            patch.object(audit,'_klipper_health',return_value={'moonraker':'SYNTHETIC'}),
        ]
        for m in self.patches:
            m.start()
            self.addCleanup(m.stop)
        import hashlib
        self.entries=[]
        self.befores={}
        self.afters={}
        for index,alias in enumerate(sorted(audit.ALLOWED)):
            if alias.startswith('config/'):
                dest=self.config/alias.split('/',1)[1]
            else:dest=self.auto/alias
            dest.parent.mkdir(parents=True,exist_ok=True)
            existed=alias in ('config/printer.cfg',
                              'klipper/auto_xy_ratos_handoff_rc16.py',
                              'workers/rc16_prepare_worker.py')
            before=('owner-original-'+alias).encode() if existed else None
            after=('experimental-beta-'+alias).encode()
            bname='original_%02d'%index if existed else None
            if before is not None:
                dest.write_bytes(before)
                (self.path/bname).write_bytes(before)
            self.befores[alias]=before
            self.afters[alias]=after
            self.entries.append({
                'dest':str(dest),'source_alias':alias,'existed':existed,
                'backup_name':bname,
                'before_sha256':hashlib.sha256(before).hexdigest() if before else None,
                'after_sha256':hashlib.sha256(after).hexdigest()})
        self.entries.append({
            'dest':str(audit.EXPECTED_LINK),'kind':'symlink',
            'existed':False,'link_target':audit.EXPECTED_LINK_TARGET})
        self.record={'format':'rc16-supervised-postprint-v1',
                     'source_rev':audit.SOURCE_SHA,
                     'created_at':'20261222T223740-56390731516e',
                     'installed':False,'files':self.entries}
        self.receipt=self.path/'receipt.json'
        self.receipt.write_text(json.dumps(self.record),encoding='utf-8')

    def test_all_origins_restored_reports_not_safe_to_print_without_side_effect(self):
        old={path:path.read_bytes() for path in self.path.iterdir()}
        report=audit.audit(self.receipt)
        self.assertEqual(report['overall_state'],'ORIGINALS_RESTORED')
        self.assertFalse(report['safe_to_print_from_this_audit'])
        self.assertFalse(report['needs_original_restore_check'])
        self.assertEqual(old,{path:path.read_bytes() for path in self.path.iterdir()})
        self.assertFalse((self.extras/'auto_xy_postprint_rc16.py').exists())

    def test_mixed_partial_rollback_is_explicit(self):
        entry=next(x for x in self.entries if x.get('source_alias')=='workers/rc16_prepare_worker.py')
        Path(entry['dest']).write_bytes(self.afters['workers/rc16_prepare_worker.py'])
        report=audit.audit(self.receipt)
        self.assertEqual(report['overall_state'],'MIXED_OR_PARTIAL_INSTALL')
        self.assertTrue(report['needs_original_restore_check'])
        item=next(x for x in report['files'] if x['file']=='workers/rc16_prepare_worker.py')
        self.assertEqual(item['state'],'BETA_VERSION_PRESENT')
        self.assertEqual(item['backup'],'BACKUP_MATCHES')

    def test_unrecognised_source_content_refuses_automatic_repair_recommendation(self):
        entry=next(x for x in self.entries if x.get('source_alias')=='config/printer.cfg')
        Path(entry['dest']).write_text('edited owner printer config')
        report=audit.audit(self.receipt)
        self.assertEqual(report['overall_state'],'MANUAL_REVIEW_REQUIRED')
        self.assertEqual(report['unexpected_file_count'],1)

    def test_missing_or_changed_private_backup_is_reported(self):
        entry=next(x for x in self.entries if x.get('source_alias')=='config/printer.cfg')
        (self.path/entry['backup_name']).write_text('mismatch')
        report=audit.audit(self.receipt)
        self.assertFalse(report['all_backup_records_valid'])
        self.assertEqual(report['overall_state'],'MANUAL_REVIEW_REQUIRED')

    def test_partial_new_files_and_expected_link_are_detected(self):
        alias='klipper/auto_xy_postprint_rc16.py'
        entry=next(x for x in self.entries if x.get('source_alias')==alias)
        Path(entry['dest']).write_bytes(self.afters[alias])
        (self.extras/'auto_xy_postprint_rc16.py').symlink_to(audit.EXPECTED_LINK_TARGET)
        report=audit.audit(self.receipt)
        self.assertEqual(report['overall_state'],'MIXED_OR_PARTIAL_INSTALL')
        self.assertEqual(report['unexpected_file_count'],0)
        self.assertEqual(report['files'][-1]['state'],'BETA_LINK_PRESENT')

    def test_unexpected_symlink_is_not_followed(self):
        link=self.extras/'auto_xy_postprint_rc16.py'
        link.symlink_to(self.receipt)
        report=audit.audit(self.receipt)
        self.assertEqual(report['overall_state'],'MANUAL_REVIEW_REQUIRED')
        self.assertEqual(report['files'][-1]['state'],'UNEXPECTED_SYMLINK')

    def test_tampered_receipt_destination_is_rejected(self):
        self.entries[0]['dest']='/etc/ssh/sshd_config'
        self.receipt.write_text(json.dumps(self.record))
        with self.assertRaisesRegex(audit.AuditRefuse,'Untrusted destination'):
            audit.audit(self.receipt)

    def test_missing_symlink_receipt_is_rejected(self):
        self.record['files'].pop()
        self.receipt.write_text(json.dumps(self.record))
        with self.assertRaisesRegex(audit.AuditRefuse,'file count'):
            audit.audit(self.receipt)

    def test_no_content_or_offset_values_are_returned(self):
        report=audit.audit(self.receipt)
        data=json.dumps(report)
        self.assertNotIn('owner-original',data)
        self.assertNotIn('experimental-beta',data)
        self.assertNotIn('SAVE_VARIABLE',data)
        self.assertFalse(report['saved_nozzle_offsets_read_or_changed'])

    def test_missing_original_file_is_visible(self):
        entry=next(x for x in self.entries if x.get('source_alias')=='workers/rc16_prepare_worker.py')
        Path(entry['dest']).unlink()
        report=audit.audit(self.receipt)
        self.assertEqual(report['overall_state'],'MANUAL_REVIEW_REQUIRED')
        self.assertEqual(next(x for x in report['files']
                              if x['file']=='workers/rc16_prepare_worker.py')['state'],
                         'ORIGINAL_FILE_MISSING')


if __name__=='__main__':
    unittest.main()
