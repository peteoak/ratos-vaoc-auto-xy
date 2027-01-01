"""Exact PR67 camera compatibility hotfix; no real printer actions."""
import ast
import importlib.util
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest

ROOT=Path(__file__).resolve().parents[1]
SCRIPT=ROOT/'scripts/rc16_postprint_detailed_xy_upgrade.py'
spec=importlib.util.spec_from_file_location('detailed_xy_upgrade',SCRIPT)
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

class PR69ThreeFileUpgrade(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        self.base=root/'auto_xy'
        (self.base/'klipper').mkdir(parents=True)
        (self.base/'workers').mkdir(parents=True)
        self.backups=root/'private'
        self.backups.mkdir()
        oldbase,oldbackups=m.BASE,m.BACKUPS
        m.BASE,m.BACKUPS=self.base,self.backups
        self.addCleanup(setattr,m,'BASE',oldbase)
        self.addCleanup(setattr,m,'BACKUPS',oldbackups)
        m.LAST_RECEIPT=None
        def write(relative,data):
            dest=self.base/relative
            dest.write_bytes(data)
            return dest
        handoff=(ROOT/'src/auto_xy_ratos_handoff_rc16_postprint_sdreset_rc16.py').read_bytes()
        worker=(ROOT/'src/tools/rc16_postprint_inline_lifecycle_rc16.py').read_bytes()
        addon=(ROOT/'tests/fixtures/rc16_pr69_addon_source.py').read_bytes()
        self.assertIn(m.blob(handoff),m.HANDOFF_BLOBS)
        self.assertEqual(m.blob(worker),m.WORKER_BLOB)
        self.assertEqual(m.blob(addon),m.SOURCES[0][2])
        write('klipper/auto_xy_ratos_handoff_rc16.py',handoff)
        write('workers/rc16_postprint_terminal_lab.py',worker)
        write('klipper/auto_xy_postprint_rc16.py',addon)
        for name,expected in m.OTHER_PR67_MODULES.items():
            data=(ROOT/'src'/name).read_bytes()
            self.assertEqual(m.blob(data),expected)
            write('klipper/'+name,data)
        self.previous=(ROOT/'tests/fixtures/rc16_pr69_addon_source.py').read_bytes()
        self.fixed=(ROOT/'tests/fixtures/rc16_pr70_addon_source.py').read_bytes()
        self.assertEqual(m.blob(self.previous),m.SOURCES[0][2])
        self.assertEqual(m.blob(self.fixed),m.SOURCES[0][3])
        self.dest=write('klipper/auto_xy_postprint_rc16.py',
                        self.previous)
        self.new_files={'auto_xy_postprint_rc16.py':self.fixed}
        for source,dest,oldblob,newblob in m.SOURCES[1:]:
            original=(ROOT/('tests/fixtures/rc16_pr69_camera_source.py'
                           if 'camera' in dest else
                           'tests/fixtures/rc16_pr69_report_source.py')).read_bytes()
            changed=(ROOT/('tests/fixtures/rc16_pr70_camera_source.py' if 'camera' in dest
                    else 'tests/fixtures/rc16_pr70_report_source.py')).read_bytes()
            self.assertEqual(m.blob(original),oldblob)
            self.assertEqual(m.blob(changed),newblob)
            write('klipper/'+dest,original)
            self.new_files[dest]=changed
        self.offsets=root/'saved_offsets.txt'
        self.offsets.write_bytes(b'XY and Z must not change')
        self.cfg=root/'printer.cfg'
        self.cfg.write_bytes(b'[include RatOS.cfg]\n#*# SAVE_CONFIG\n')
        self.pp={
            'enabled':True,'hook_installed':True,
            'cancel_entry_guard_healthy':True,
            'next_print_armed':False,'active_postprint_session':False,
            'owner_mechanical_clearance_ack':False,
            'replaces_end_print':False,'replaces_finish_gate':False,
            'terminal_position_proof':'SIGNED_INLINE_ANCHOR_V2',
            'printing_start_marker':'AUTHENTICATED_PRINTING_BEGAN_V1',
            'postprint_measurement_type':'ABSOLUTE_FINAL_XY_V1',
            'original_end_hook_registered':True,
            'native_vaoc_active_print_qualified':False,
            'operator_supervised_postprint_trial_available':True,
            'native_macro_source_fingerprints_match':True,
        }
        # Preserve original live loaded-runtime verification as distinct
        # from source hash verification and simulate an actual service reload.
        self.patches=[
            patch.object(m,'live',side_effect=lambda expect_new=False:{
                'status':'FINAL_ONLY_NATIVE_HOOK_IDLE_GUARDED' if expect_new
                         else 'ORIGINAL_PR62_IDLE_GUARDED'}),
            patch.object(m,'running',return_value={
                'MainPID':'224','InvocationID':'a'*32,
                'ActiveState':'active','SubState':'running'}),
            patch.object(m,'sudo_auth',return_value=None),
            patch.object(m,'downloads',return_value=self.new_files),
            patch.object(m,'restart',side_effect=lambda before,expect_new:{
                'status':'FINAL_ONLY_NATIVE_HOOK_IDLE_GUARDED' if expect_new
                         else 'ORIGINAL_PR62_IDLE_GUARDED'}),
        ]
        for a in self.patches:
            a.start()
            self.addCleanup(a.stop)

    def test_readonly_check_is_exact_pr67_and_does_not_create_receipt(self):
        res=m.inspect()
        self.assertEqual(res['status'],'READY_FOR_DETAILED_NOZZLE_XY_UPGRADE')
        self.assertEqual(res['files'],3)
        self.assertEqual(list(self.backups.iterdir()),[])
        self.assertEqual(self.dest.read_bytes(),self.previous)

    def test_installer_replaces_only_camera_and_restores_private_exact_backup(self):
        before={str(p.relative_to(self.base)):p.read_bytes()
                for d in ('klipper','workers')
                for p in (self.base/d).glob('*.py')}
        res=m.install()
        self.assertEqual(res['status'],'NEW_RUNTIME_VERIFIED')
        self.assertEqual(res['patched_component'],'postprint_camera_report_and_addon_only')
        self.assertFalse(res['physical_printer_tested'])
        self.assertEqual(self.dest.read_bytes(),self.fixed)
        for dest,payload in self.new_files.items():
            self.assertEqual((self.base/'klipper'/dest).read_bytes(),payload)
        self.assertEqual(m.inspect()['status'],'DETAILED_NOZZLE_XY_RUNTIME_VERIFIED')
        rc=Path(res['receipt'])
        self.assertEqual(rc.stat().st_mode&0o777,0o600)
        self.assertEqual(rc.parent.stat().st_mode&0o777,0o700)
        self.assertEqual(len(json.loads(rc.read_text())['files']),3)
        for relative,original in before.items():
            if Path(relative).name not in self.new_files:
                self.assertEqual((self.base/relative).read_bytes(),original)
        restored=m.rollback(str(rc))
        self.assertEqual(restored['status'],'ORIGINAL_RUNTIME_VERIFIED')
        self.assertEqual(self.dest.read_bytes(),self.previous)
        for source,dest,oldblob,newblob in m.SOURCES:
            self.assertEqual(m.blob((self.base/'klipper'/dest).read_bytes()),oldblob)
        self.assertEqual(self.offsets.read_bytes(),b'XY and Z must not change')
        self.assertEqual(self.cfg.read_bytes(),b'[include RatOS.cfg]\n#*# SAVE_CONFIG\n')

    def test_restart_failure_rolls_back_after_source_swap(self):
        count=[]
        def fail_once(before,expect_new):
            count.append(expect_new)
            if len(count)==1:
                raise m.Refuse('NEW_RUNTIME_NOT_AVAILABLE')
            return {'status':'ORIGINAL_PR62_IDLE_GUARDED'}
        with patch.object(m,'restart',side_effect=fail_once):
            with self.assertRaisesRegex(m.Refuse,
                                        'INSTALL_REFUSED_ORIGINAL_RUNTIME_RESTORED'):
                m.install()
        self.assertEqual(count,[True,False])
        self.assertEqual(self.dest.read_bytes(),self.previous)

    def test_unreviewed_camera_or_addon_edits_refused_before_changes(self):
        self.dest.write_bytes(b'#owner edited')
        with self.assertRaisesRegex(m.Refuse,'UNKNOWN_OWNER_MODIFIED'):
            m.inspect()
        self.dest.write_bytes(self.previous)
        (self.base/'klipper/auto_xy_postprint_rc16.py').write_bytes(b'#owner edited')
        with self.assertRaisesRegex(m.Refuse,'UNKNOWN_OWNER_MODIFIED_POSTPRINT_SOURCE'):
            m.inspect()
        self.assertEqual(list(self.backups.iterdir()),[])

    def test_private_corruption_refuses_rollback(self):
        res=m.install()
        rc=Path(res['receipt'])
        (rc.parent/'original_0.py').write_bytes(b'corrupt')
        with self.assertRaisesRegex(m.Refuse,'PRIVATE_BACKUP_CORRUPTED'):
            m.rollback(str(rc))

    def test_button_macro_ALREADY_passes_ack_one(self):
        cfg=(ROOT/'config/auto_xy_postprint_rc16.cfg').read_text()
        self.assertIn('[gcode_macro AUTO_XY_POSTPRINT_NEXT_ON]',cfg)
        self.assertIn('AUTOXY_POSTPRINT_NEXT_ON ACK=1',cfg)
        self.assertIn('[gcode_macro AUTO_XY_POSTPRINT_NEXT_OFF]',cfg)

    def test_camera_integration_uses_only_real_gate_controller_attrs(self):
        sys.path.insert(0,str(ROOT/'src'))
        from auto_xy_postprint_final_only_camera_rc16 import REQUIRED_GATE_ATTRS
        original=(ROOT/'src/auto_xy_gate.py').read_text()
        self.assertNotIn('_motion_x_zero',REQUIRED_GATE_ATTRS)
        self.assertNotIn('_scale_axis_baselines',REQUIRED_GATE_ATTRS)
        for attr in REQUIRED_GATE_ATTRS:
            self.assertIn(attr,original)
        self.assertTrue(ast.parse(SCRIPT.read_text(),
                                  feature_version=(3,9)).body)
        self.assertEqual(len(m.SOURCES),3)

if __name__=='__main__':
    unittest.main()
