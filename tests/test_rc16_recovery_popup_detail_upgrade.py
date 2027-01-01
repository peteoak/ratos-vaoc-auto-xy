"""One-file RC16 protected recovery popup upgrade: test offline transaction.

Actual printer's postprint module, original RatOS macros, offset files,
protected handoff and generated-file worker are never mutated.
"""
import ast
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest

ROOT=Path(__file__).resolve().parents[1]
PATH=ROOT/'scripts/rc16_recovery_popup_detail_upgrade.py'
spec=importlib.util.spec_from_file_location('rc16_recovery_popup_detail_upgrade',PATH)
installer=importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)

class PopupUpgradeTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root=Path(temp.name)
        self.base=root/'auto_xy'
        (self.base/'klipper').mkdir(parents=True)
        (self.base/'workers').mkdir(parents=True)
        self.backups=root/'private'
        self.backups.mkdir()
        old_base,old_backups=installer.BASE,installer.BACKUPS
        installer.BASE,installer.BACKUPS=self.base,self.backups
        self.addCleanup(setattr,installer,'BASE',old_base)
        self.addCleanup(setattr,installer,'BACKUPS',old_backups)
        installer.LAST_RECEIPT=None
        self.original=(ROOT/'src/auto_xy_gate_rc16.py').read_bytes()
        self.updated=(ROOT/'src/auto_xy_gate_rc16_recovery_detail.py').read_bytes()
        self.assertEqual(installer.blob(self.original),installer.SOURCES[0][2])
        self.assertEqual(installer.blob(self.updated),installer.SOURCES[0][3])
        self.gate=self.base/'klipper/auto_xy_gate.py'
        self.gate.write_bytes(self.original)
        handoff=(ROOT/'src/auto_xy_ratos_handoff_rc16_postprint_sdreset_rc16.py').read_bytes()
        worker=(ROOT/'src/tools/rc16_postprint_inline_lifecycle_rc16.py').read_bytes()
        self.assertIn(installer.blob(handoff),installer.HANDOFF_BLOBS)
        self.assertEqual(installer.blob(worker),installer.WORKER_BLOB)
        self.handoff=self.base/'klipper/auto_xy_ratos_handoff_rc16.py'
        self.handoff.write_bytes(handoff)
        self.worker=self.base/'workers/rc16_postprint_terminal_lab.py'
        self.worker.write_bytes(worker)
        self.postprint=self.base/'klipper/auto_xy_postprint_rc16.py'
        self.postprint.write_bytes(b'#existing user installed postprint module\n')
        self.config=root/'printer.cfg'
        self.config.write_bytes(b'[include RatOS.cfg]\n#*# SAVE_CONFIG\n')
        self.saved=root/'saved_variables.cfg'
        self.saved.write_bytes(b'idex_xoffset=-0.127329409629779')
        self.mock=[
            patch.object(installer,'running',return_value={
                'MainPID':'900','InvocationID':'a'*32,
                'ActiveState':'active','SubState':'running'}),
            patch.object(installer,'sudo_auth',return_value=None),
            patch.object(installer,'downloads',
                         return_value={'auto_xy_gate.py':self.updated}),
            patch.object(installer,'live',side_effect=lambda expect_new=False:{
                'status':'FINAL_ONLY_NATIVE_HOOK_IDLE_GUARDED'}),
            patch.object(installer,'restart',side_effect=lambda before,expect_new:{
                'status':'FINAL_ONLY_NATIVE_HOOK_IDLE_GUARDED'}),
        ]
        for m in self.mock:
            m.start()
            self.addCleanup(m.stop)

    def test_checks_exact_old_and_patches_one_file_only(self):
        status=installer.inspect()
        self.assertEqual(status['status'],'READY_FOR_RECOVERY_POPUP_DETAIL_UPGRADE')
        self.assertEqual(status['files'],1)
        self.assertEqual(list(self.backups.iterdir()),[])
        out=installer.install()
        self.assertEqual(out['status'],'NEW_RUNTIME_VERIFIED')
        self.assertEqual(out['patched_component'],'auto_xy_gate_display_only')
        self.assertFalse(out['physical_printer_tested'])
        self.assertEqual(self.gate.read_bytes(),self.updated)
        self.assertEqual(installer.inspect()['status'],
                         'RECOVERY_POPUP_DETAIL_SOURCE_INSTALLED')
        receipt=Path(out['receipt'])
        self.assertEqual(receipt.stat().st_mode&0o777,0o600)
        self.assertEqual(receipt.parent.stat().st_mode&0o777,0o700)
        self.assertEqual(len(json.loads(receipt.read_text())['files']),1)
        result=installer.rollback(str(receipt))
        self.assertEqual(result['status'],'ORIGINAL_RUNTIME_VERIFIED')
        self.assertEqual(self.gate.read_bytes(),self.original)
        self.assertEqual(self.postprint.read_bytes(),
                         b'#existing user installed postprint module\n')
        self.assertEqual(self.config.read_bytes(),
                         b'[include RatOS.cfg]\n#*# SAVE_CONFIG\n')
        self.assertEqual(self.saved.read_bytes(),b'idex_xoffset=-0.127329409629779')

    def test_restart_failure_restores_exact_source(self):
        calls=[]
        def fail_once(before,expect_new):
            calls.append(expect_new)
            if len(calls)==1:raise installer.Refuse('SIMULATED_NEW_KLIPPER_FAILURE')
            return {'status':'ORIGINAL_RC16_RESTORED'}
        with patch.object(installer,'restart',side_effect=fail_once):
            with self.assertRaisesRegex(installer.Refuse,
                                        'INSTALL_REFUSED_ORIGINAL_RUNTIME_RESTORED'):
                installer.install()
        self.assertEqual(calls,[True,False])
        self.assertEqual(self.gate.read_bytes(),self.original)

    def test_owner_edited_gate_or_source_mismatch_refused(self):
        self.gate.write_bytes(b'#owner change')
        with self.assertRaisesRegex(installer.Refuse,
                                    'UNKNOWN_OWNER_MODIFIED_POSTPRINT_SOURCE'):
            installer.inspect()
        self.assertEqual(list(self.backups.iterdir()),[])

    def test_python39_and_no_extra_install_target(self):
        self.assertTrue(ast.parse(PATH.read_text(),
                                  feature_version=(3,9)).body)
        self.assertEqual(len(installer.SOURCES),1)
        self.assertEqual(installer.SOURCES[0][1],'auto_xy_gate.py')
        self.assertNotIn('printer.cfg',str(installer.SOURCES))
        self.assertNotIn('SAVE_VARIABLE VARIABLE=',PATH.read_text())

if __name__=='__main__':
    unittest.main()
