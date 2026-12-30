"""Source-pinned final-only RatOS native owner end-hook transactional upgrade.

All paths are temporary. Klipper, Moonraker, source download, restart and
interactive sudo are mocked. No physical printer, file or offset is touched.
"""
import ast
import importlib.util
import json
from pathlib import Path
import tempfile
from unittest.mock import patch
import unittest

ROOT=Path(__file__).resolve().parents[1]
SCRIPT=ROOT/'scripts/rc16_postprint_final_only_endhook_upgrade.py'
spec=importlib.util.spec_from_file_location('final_end_hook_upgrade',SCRIPT)
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
class Installer(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root=Path(temp.name)
        self.base=root/'auto_xy'
        (self.base/'klipper').mkdir(parents=True)
        (self.base/'workers').mkdir(parents=True)
        self.backups=root/'private'
        self.backups.mkdir()
        self.saved=(m.BASE,m.BACKUPS)
        m.BASE,m.BACKUPS=self.base,self.backups
        self.addCleanup(setattr,m,'BASE',self.saved[0])
        self.addCleanup(setattr,m,'BACKUPS',self.saved[1])
        m.LAST_RECEIPT=None
        handoff=(ROOT/'src/auto_xy_ratos_handoff_rc16_postprint_sdreset_rc16.py').read_bytes()
        worker=(ROOT/'src/tools/rc16_postprint_inline_lifecycle_rc16.py').read_bytes()
        self.assertIn(m.blob(handoff),m.HANDOFF_BLOBS)
        self.assertEqual(m.blob(worker),m.WORKER_BLOB)
        (self.base/'klipper/auto_xy_ratos_handoff_rc16.py').write_bytes(handoff)
        (self.base/'workers/rc16_postprint_terminal_lab.py').write_bytes(worker)
        self.original=(ROOT/'src/auto_xy_postprint_inline_motion_rc16.py').read_bytes()
        self.assertEqual(m.blob(self.original),m.SOURCES[0][2])
        (self.base/'klipper/auto_xy_postprint_rc16.py').write_bytes(self.original)
        self.new={}
        for name,dest,old,new in m.SOURCES:
            buf=(ROOT/name).read_bytes()
            self.assertEqual(m.blob(buf),new)
            self.new[dest]=buf
            if old is None:self.assertFalse((self.base/'klipper'/dest).exists())
        self.owner=root/'saved_offsets.txt'
        self.owner.write_bytes(b'idex_xoffset=-.127329409629779')
        self.config=root/'printer.cfg'
        self.config.write_bytes(b'BEACON ORIGINAL CONFIG\n#*# SAVE_CONFIG\n')
        self.patches=[
            patch.object(m,'live',side_effect=lambda expect_new=False:{
                'status':'FINAL_ONLY_NATIVE_HOOK_IDLE_GUARDED'
                    if expect_new else 'ORIGINAL_PR62_IDLE_GUARDED'}),
            patch.object(m,'running',return_value={
                'MainPID':'222','InvocationID':'a'*32,
                'ActiveState':'active','SubState':'running'}),
            patch.object(m,'sudo_auth',return_value=None),
            patch.object(m,'downloads',return_value=self.new),
            patch.object(m,'restart',side_effect=lambda old,expect_new:
                {'status':'FINAL_ONLY_NATIVE_HOOK_IDLE_GUARDED'
                    if expect_new else 'ORIGINAL_PR62_IDLE_GUARDED'})
        ]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)
    def test_readonly_check_no_writes(self):
        self.assertEqual(m.inspect()['status'],
                         'READY_FOR_SUPERVISED_FINAL_ONLY_SOURCE_INSTALL')
        self.assertEqual(list(self.backups.iterdir()),[])
        self.assertEqual((self.base/'klipper/auto_xy_postprint_rc16.py').read_bytes(),
                         self.original)
        self.assertFalse((self.base/'klipper/auto_xy_postprint_user_end_hook_rc16.py').exists())
    def test_upgrade_one_source_five_new_modules_and_rollback_exact(self):
        res=m.install()
        self.assertEqual(res['status'],'NEW_RUNTIME_VERIFIED')
        self.assertFalse(res['camera_motion_authorized'])
        self.assertFalse(res['native_vaoc_active_print_qualified'])
        self.assertFalse(res['physical_printer_tested'])
        self.assertEqual(m.inspect()['status'],
                         'FINAL_ONLY_CODE_INSTALLED_DEFAULT_OFF')
        for dest,buf in self.new.items():
            self.assertEqual((self.base/'klipper'/dest).read_bytes(),buf)
        rc=Path(res['receipt'])
        self.assertEqual(rc.stat().st_mode&0o777,0o600)
        self.assertEqual(rc.parent.stat().st_mode&0o777,0o700)
        doc=json.loads(rc.read_text())
        self.assertEqual(doc['schema'],m.SCHEMA)
        self.assertEqual(len(doc['files']),len(m.SOURCES))
        for _,dest,old,new in m.SOURCES:
            if old is None:self.assertIsNone(doc['files'][dest]['old_blob'])
        out=m.rollback(str(rc))
        self.assertEqual(out['status'],'ORIGINAL_RUNTIME_VERIFIED')
        self.assertEqual((self.base/'klipper/auto_xy_postprint_rc16.py').read_bytes(),
                         self.original)
        for _,dest,old,new in m.SOURCES[1:]:
            self.assertFalse((self.base/'klipper'/dest).exists())
        self.assertEqual(self.owner.read_bytes(),b'idex_xoffset=-.127329409629779')
        self.assertEqual(self.config.read_bytes(),b'BEACON ORIGINAL CONFIG\n#*# SAVE_CONFIG\n')
    def test_failed_runtime_restart_restores_original_and_unlinks_new(self):
        calls=[]
        def fail_once(before,expect_new):
            calls.append(expect_new)
            if len(calls)==1:raise m.Refuse('SIMULATED_NEW_RUNTIME_REFUSED')
            return {'status':'ORIGINAL_PR62_IDLE_GUARDED'}
        with patch.object(m,'restart',side_effect=fail_once):
            with self.assertRaisesRegex(m.Refuse,
                                        'INSTALL_REFUSED_ORIGINAL_RUNTIME_RESTORED'):
                m.install()
        self.assertEqual(calls,[True,False])
        self.assertEqual((self.base/'klipper/auto_xy_postprint_rc16.py').read_bytes(),
                         self.original)
        for _,dest,old,new in m.SOURCES[1:]:
            self.assertFalse((self.base/'klipper'/dest).exists())
    def test_unknown_owner_modification_blocks_without_backup(self):
        (self.base/'klipper/auto_xy_postprint_rc16.py').write_bytes(b'#custom')
        with self.assertRaisesRegex(m.Refuse,'UNKNOWN_OWNER_MODIFIED'):
            m.inspect()
        self.assertEqual(list(self.backups.iterdir()),[])
    def test_partial_helper_changes_and_owner_edited_rollback_refuse(self):
        newkey=m.SOURCES[1][1]
        (self.base/'klipper'/newkey).write_bytes(b'#owner')
        with self.assertRaisesRegex(m.Refuse,'UNKNOWN_OWNER_MODIFIED'):
            m.inspect()
        (self.base/'klipper'/newkey).unlink()
        res=m.install()
        (self.base/'klipper'/newkey).write_bytes(b'#owner edit')
        with self.assertRaisesRegex(m.Refuse,'OWNER_EDIT_OR_SOURCE_MODE_REFUSED'):
            m.rollback(res['receipt'])
    def test_private_backup_corruption_refuses(self):
        res=m.install()
        receipt=Path(res['receipt'])
        (receipt.parent/'original_0.py').write_bytes(b'#not original')
        with self.assertRaisesRegex(m.Refuse,'PRIVATE_BACKUP_CORRUPTED'):
            m.rollback(str(receipt))
        self.assertEqual((self.base/'klipper/auto_xy_postprint_rc16.py').read_bytes(),
                         self.new['auto_xy_postprint_rc16.py'])
    def test_pin_and_python39_and_no_owner_print_settings_writes(self):
        raw=SCRIPT.read_text()
        self.assertTrue(ast.parse(raw,feature_version=(3,9)).body)
        self.assertEqual(len(m.SOURCES),6)
        self.assertNotIn('printer.cfg',repr(m.SOURCES))
        self.assertNotIn('auto_xy_gate.py',repr(m.SOURCES))
        self.assertNotIn('auto_xy_ratos_handoff_rc16.py',repr(m.SOURCES))
        self.assertNotIn('rc16_postprint_terminal_lab.py',repr(m.SOURCES))
if __name__=='__main__':
    unittest.main()
