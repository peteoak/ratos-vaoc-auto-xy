"""Read-only compressed and oversized Klipper audit coverage."""
import ast
import gzip
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/'scripts/rc16_postprint_failed_install_large_log_audit.py'
SPEC=importlib.util.spec_from_file_location('loglarge',SOURCE)
large=importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(large)


class LargeHistoricalLogTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)/'logs'
        self.root.mkdir()

    def test_source_parses_on_actual_pi_python39(self):
        self.assertTrue(ast.parse(SOURCE.read_text(),feature_version=(3,9)).body)

    def test_plain_huge_archive_now_read_bounded_with_error_categories(self):
        p=self.root/'klippy.log.2'
        with p.open('wb') as stream:
            stream.seek(70*1024*1024)
            stream.write(b'\n2026-12-22 22:37:40 Error loading module auto_xy_postprint_rc16\n'
                         b'RuntimeError: camera URL with password=do-not-expose\n')
        result=large.inspect(p)
        self.assertEqual(result['status'],'SCANNED')
        self.assertEqual(result['format'],'plain')
        self.assertGreater(result['classification_counts']['klipper_module_load'],0)
        self.assertGreater(result['classification_counts']['date_2026_12_22_markers'],0)
        self.assertNotIn('do-not-expose',json.dumps(result))
        self.assertNotIn('URL',json.dumps(result))

    def test_gzip_log_not_treated_as_binary_garbage(self):
        p=self.root/'klippy.log.1.gz'
        with gzip.open(p,'wb') as fh:
            fh.write(b'2026-12-22 22:37:48 ModuleNotFoundError: '
                     b'No module named auto_xy_postprint_rc16; '
                     b'token=FAKE_PRIVATE_SECRET\n')
        r=large.inspect(p)
        self.assertEqual(r['format'],'gzip')
        self.assertGreater(r['classification_counts']['klipper_python_exception'],0)
        self.assertEqual(r['source_name_mentions']['postprint_addon'],1)
        self.assertNotIn('FAKE_PRIVATE_SECRET',json.dumps(r))

    def test_read_only_and_keeps_original_content(self):
        p=self.root/'klippy.log'
        p.write_bytes(b'Klipper test log\nAttributeError: missing attr\n')
        before=p.stat().st_mtime_ns
        raw=p.read_bytes()
        r=large.inspect(p)
        self.assertEqual(r['status'],'SCANNED')
        self.assertEqual(p.read_bytes(),raw)
        self.assertEqual(p.stat().st_mtime_ns,before)

    def test_truncated_tail_must_not_claim_complete_for_huge_logs(self):
        p=self.root/'klippy.log'
        with p.open('wb') as fh:
            fh.truncate(16*1024*1024)
            fh.seek(16*1024*1024-120)
            fh.write(b'\nTraceback (most recent call last):\n')
        with patch.object(large,'MAX_UNCOMPRESSED_STREAM',1024*1024):
            r=large.inspect(p)
        self.assertEqual(r['status'],'SCANNED_PARTIAL')
        self.assertGreater(r['classification_counts']['traceback_marker'],0)
        self.assertFalse(r['historical_root_cause_proven'])

    def test_reject_symlink_private_path(self):
        original=self.root/'private-code'
        original.write_text('APIKEY_PRIVATE')
        link=self.root/'klippy.log.5'
        link.symlink_to(original)
        r=large.audit(self.root)
        self.assertEqual(r['files'][0]['status'],'LINKED_FILE')
        self.assertNotIn('APIKEY_PRIVATE',json.dumps(r))

    def test_no_error_matches_cannot_exclude_history(self):
        (self.root/'klippy.log').write_text('normal shutdown\n')
        result=large.audit(self.root)
        self.assertTrue(result['cause_of_2026_12_22_install_error_still_unproven'])
        self.assertEqual(result['files'][0]['classification_counts'],{})
        self.assertTrue(result['service_was_not_restarted'])
        self.assertFalse(result['saved_offsets_modified'])

    def test_gzip_malformed_archives_classified_without_content(self):
        p=self.root/'klippy.log.3.gz'
        p.write_bytes(b'\x1f\x8b' + b'INVALID_SECRET' * 10)
        r=large.inspect(p)
        self.assertEqual(r['status'],'UNREADABLE_ARCHIVED_LOG')
        self.assertNotIn('INVALID_SECRET',json.dumps(r))

    def test_bounded_num_archives_not_silently_complete(self):
        for i in range(15):
            (self.root/('klippy.log.%02d'%i)).write_text('no errors')
        r=large.audit(self.root)
        self.assertEqual(len(r['files']),12)
        self.assertEqual(r['files_omitted_due_to_limit'],3)


if __name__=='__main__':
    unittest.main()
