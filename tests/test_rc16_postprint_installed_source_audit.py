"""Offline tests for read-only installed AutoXY source audit."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

PATH=Path(__file__).resolve().parents[1]/'scripts/rc16_postprint_installed_source_audit.py'
sp=importlib.util.spec_from_file_location('rc16_site_hashes',PATH)
audit=importlib.util.module_from_spec(sp)
sp.loader.exec_module(audit)


class ReadOnlySiteHashes(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        (self.root/'klipper').mkdir()
        (self.root/'workers').mkdir()
        (self.root/'vision').mkdir()

    def test_source_hash_returned_without_user_content(self):
        private='https://camera.invalid/snapshot?secret=test-password'
        (self.root/'klipper'/'auto_xy_gate.py').write_text(private)
        result=audit.audit(self.root)
        item=result['paths']['controller']['klipper/auto_xy_gate.py']
        self.assertEqual(item['status'],'SOURCE_PRESENT')
        self.assertEqual(len(item['sha256']),64)
        self.assertTrue(result['no_printer_changes'])
        self.assertFalse(result['not_an_installation'] is False)
        self.assertFalse(result['klipper_sources_loaded_proven'])
        self.assertNotIn('test-password',json.dumps(result))
        self.assertNotIn('camera.invalid',json.dumps(result))
        self.assertEqual(result['paths']['handoff'][
            'klipper/auto_xy_ratos_handoff_rc16.py']['status'],'NOT_PRESENT')

    def test_repeat_reads_are_consistent_and_do_not_change_files(self):
        p=self.root/'klipper'/'auto_xy_gate.py'
        p.write_bytes(b'known RC16 source code')
        before=p.read_bytes()
        x=audit.audit(self.root)
        y=audit.audit(self.root)
        self.assertEqual(x['paths']['controller'],y['paths']['controller'])
        self.assertEqual(p.read_bytes(),before)
        self.assertEqual(set(x['paths']),set(audit.SOURCES))

    def test_symlinks_refused(self):
        real=self.root/'safe_temp.py'
        real.write_text('secrets')
        (self.root/'klipper'/'auto_xy_gate.py').symlink_to(real)
        item=audit.examine(self.root,'klipper/auto_xy_gate.py')
        self.assertEqual(item['status'],'NOT_SAFE_REGULAR_SOURCE')
        (self.root/'klipper'/'auto_xy_gate.py').unlink()
        (self.root/'klipper').rename(self.root/'private')
        (self.root/'klipper').symlink_to(self.root/'private',target_is_directory=True)
        item=audit.examine(self.root,'klipper/auto_xy_gate.py')
        self.assertEqual(item['status'],'SYMLINK_PATH')

    def test_absolute_or_traversal_not_allowed(self):
        for text in ('../secret','/home/pi/private','x\\secret'):
            self.assertEqual(audit.examine(self.root,text)['status'],
                             'INVALID_PATH')

    def test_oversize_or_empty_regular_file_refused(self):
        p=self.root/'klipper'/'auto_xy_gate.py'
        p.write_bytes(b'')
        self.assertEqual(audit.examine(self.root,'klipper/auto_xy_gate.py')[
            'status'],'EMPTY_OR_OVERSIZED_SOURCE')
        p.write_bytes(b'x'*(audit.MAX_SOURCE_BYTES+1))
        self.assertEqual(audit.examine(self.root,'klipper/auto_xy_gate.py')[
            'status'],'EMPTY_OR_OVERSIZED_SOURCE')

    def test_hardlinked_source_refused(self):
        p=self.root/'klipper'/'auto_xy_gate.py'
        p.write_bytes(b'module')
        q=self.root/'other.py'
        import os
        os.link(p,q)
        self.assertEqual(audit.examine(self.root,'klipper/auto_xy_gate.py')[
            'status'],'NOT_SAFE_REGULAR_SOURCE')

    def test_absent_or_untrusted_root_refused(self):
        self.assertIn('error',audit.audit(self.root/'does_not_exist'))
        link=self.root/'linked_root'
        link.symlink_to(self.root,target_is_directory=True)
        self.assertIn('error',audit.audit(link))


if __name__=='__main__':
    unittest.main()
