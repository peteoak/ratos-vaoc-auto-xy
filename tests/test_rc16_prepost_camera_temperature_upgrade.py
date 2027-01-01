"""Pre/post camera temperature upgrade, exact RC16 or PR71 gate source.

No external access, printer motion, file mutation outside temporary paths.
"""
import ast
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest

ROOT=Path(__file__).resolve().parents[1]
SCRIPT=ROOT/'scripts/rc16_prepost_camera_temperature_upgrade.py'
spec=importlib.util.spec_from_file_location('prepost_temp_installer',SCRIPT)
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

class SourcePinTransaction(unittest.TestCase):
    def setUp(self):
        t=TemporaryDirectory();self.addCleanup(t.cleanup)
        root=Path(t.name);self.base=root/'auto_xy';self.backups=root/'private'
        (self.base/'klipper').mkdir(parents=True)
        (self.base/'workers').mkdir()
        self.backups.mkdir()
        original=(m.BASE,m.BACKUPS,m.SOURCES)
        m.BASE,m.BACKUPS=self.base,self.backups
        self.addCleanup(setattr,m,'BASE',original[0])
        self.addCleanup(setattr,m,'BACKUPS',original[1])
        self.addCleanup(setattr,m,'SOURCES',original[2])
        m.LAST_RECEIPT=None
        for source,destination in [
            ('src/auto_xy_ratos_handoff_rc16_postprint_sdreset_rc16.py',
             'klipper/auto_xy_ratos_handoff_rc16.py'),
            ('src/tools/rc16_postprint_inline_lifecycle_rc16.py',
             'workers/rc16_postprint_terminal_lab.py')]:
            (self.base/destination).write_bytes((ROOT/source).read_bytes())
        for name,expected in m.OTHER_PR67_MODULES.items():
            bytes_=(ROOT/'src'/name).read_bytes()
            self.assertEqual(m.blob(bytes_),expected)
            (self.base/'klipper'/name).write_bytes(bytes_)
        self.extras={}
        for source,dest,old,new in m.SHARED_SOURCES:
            name=('addon' if 'auto_xy_postprint_rc16.py'==dest else
                  'camera' if 'camera' in dest else 'report')
            oldbytes=(ROOT/('tests/fixtures/rc16_pr70_'+name+
                            '_source.py')).read_bytes()
            newbytes=(ROOT/('tests/fixtures/rc16_pr72_addon_source.py'
                            if dest=='auto_xy_postprint_rc16.py'
                            else source)).read_bytes()
            self.assertEqual(m.blob(oldbytes),old)
            self.assertEqual(m.blob(newbytes),new)
            (self.base/'klipper'/dest).write_bytes(oldbytes)
            self.extras[dest]=(oldbytes,newbytes)
        self.cfg=root/'printer.cfg'
        self.cfg.write_bytes(b'[include RatOS.cfg]\n#*# SAVE_CONFIG\n')
        self.offset=root/'saved_offsets.txt'
        self.offset.write_bytes(b'idex_xoffset=-0.127329409629779')
        self.gate=self.base/'klipper/auto_xy_gate.py'
        self.mocks=[
            patch.object(m,'live',side_effect=lambda expect_new=False:{
                'status':'FINAL_ONLY_NATIVE_HOOK_IDLE_GUARDED' if expect_new
                else 'ORIGINAL_RC16_IDLE_GUARDED'}),
            patch.object(m,'running',return_value={'MainPID':'42',
                'InvocationID':'a'*32,'ActiveState':'active',
                'SubState':'running'}),
            patch.object(m,'sudo_auth',return_value=None),
            patch.object(m,'restart',side_effect=lambda prior,expect_new:{
                'status':'FINAL_ONLY_NATIVE_HOOK_IDLE_GUARDED' if expect_new
                else 'ORIGINAL_RC16_IDLE_GUARDED'}),
        ]
        for patcher in self.mocks:
            patcher.start();self.addCleanup(patcher.stop)

    def prepare_gate(self,variant):
        if variant==0:
            src='src/auto_xy_gate_rc16.py'
        else:
            src='src/auto_xy_gate_rc16_recovery_detail.py'
        before=(ROOT/src).read_bytes()
        self.gate.write_bytes(before)
        selected=m.select_gate_variant()
        self.assertEqual(selected,m.GATE_VARIANTS[variant])
        after=(ROOT/selected[0]).read_bytes()
        self.assertEqual(m.blob(before),selected[2])
        self.assertEqual(m.blob(after),selected[3])
        self.assertEqual(len(m.SOURCES),4)
        self.payload={selected[1]:after}
        self.payload.update({dest:new for dest,(_old,new)
                             in self.extras.items()})
        return before,after

    def test_each_known_original_controller_installs_and_rolls_back(self):
        for variant in (0,1):
            with self.subTest(variant=variant):
                if self.gate.exists():self.gate.unlink()
                original,updated=self.prepare_gate(variant)
                with patch.object(m,'downloads',return_value=self.payload):
                    status=m.inspect()
                    self.assertEqual(status['status'],
                                     'READY_FOR_CAMERA_TEMPERATURE_EVIDENCE_UPGRADE')
                    self.assertEqual(status['files'],4)
                    self.assertEqual(list(self.backups.glob('*.json')),[])
                    result=m.install()
                    self.assertEqual(result['status'],'NEW_RUNTIME_VERIFIED')
                    self.assertEqual(result['patched_component'],
                                     'camera_temperature_evidence_four_modules')
                    self.assertFalse(result['physical_printer_tested'])
                    self.assertEqual(self.gate.read_bytes(),updated)
                    for dest,(old,new) in self.extras.items():
                        self.assertEqual((self.base/'klipper'/dest).read_bytes(),new)
                    receipt=Path(result['receipt'])
                    self.assertEqual(receipt.stat().st_mode&0o777,0o600)
                    self.assertEqual(receipt.parent.stat().st_mode&0o777,0o700)
                    self.assertEqual(len(json.loads(receipt.read_text())['files']),4)
                    m.select_gate_variant()
                    self.assertEqual(m.inspect()['status'],
                                     'CAMERA_TEMPERATURE_EVIDENCE_RUNTIME_VERIFIED')
                    roll=m.rollback(str(receipt))
                    self.assertEqual(roll['status'],'ORIGINAL_RUNTIME_VERIFIED')
                    self.assertEqual(self.gate.read_bytes(),original)
                    for dest,(old,new) in self.extras.items():
                        self.assertEqual((self.base/'klipper'/dest).read_bytes(),old)
                    self.assertEqual(self.offset.read_bytes(),
                                     b'idex_xoffset=-0.127329409629779')
                    self.assertEqual(self.cfg.read_bytes(),
                                     b'[include RatOS.cfg]\n#*# SAVE_CONFIG\n')
                    # Next variant test requires original other modules.
                    for dest,(old,new) in self.extras.items():
                        self.assertEqual((self.base/'klipper'/dest).read_bytes(),old)

    def test_unknown_controller_refused_without_backups(self):
        self.gate.write_bytes(b'# edited locally')
        with self.assertRaisesRegex(m.Refuse,
                                    'UNKNOWN_INSTALLED_CONTROLLER_VARIANT'):
            m.select_gate_variant()
        self.assertEqual(list(self.backups.iterdir()),[])

    def test_partial_module_update_refused(self):
        self.prepare_gate(0)
        self.extras.update({})
        (self.base/'klipper/auto_xy_postprint_rc16.py').write_bytes(
            self.extras['auto_xy_postprint_rc16.py'][1])
        with self.assertRaisesRegex(m.Refuse,'PARTIAL_SOURCE_STATE_REFUSED'):
            m.inspect()

    def test_failure_restores_all_original_modules(self):
        old,_new=self.prepare_gate(1)
        count=[]
        def fail_first(prior,expect_new):
            count.append(expect_new)
            if len(count)==1:
                raise m.Refuse('SIMULATED_RESTART_FAILURE')
            return {'status':'ORIGINAL_RC16_IDLE_GUARDED'}
        with patch.object(m,'downloads',return_value=self.payload),\
             patch.object(m,'restart',side_effect=fail_first):
            with self.assertRaisesRegex(m.Refuse,
                                        'INSTALL_REFUSED_ORIGINAL_RUNTIME_RESTORED'):
                m.install()
        self.assertEqual(count,[True,False])
        self.assertEqual(self.gate.read_bytes(),old)
        for dest,(original,_updated) in self.extras.items():
            self.assertEqual((self.base/'klipper'/dest).read_bytes(),original)

    def test_script_source_is_python39_and_no_owner_config_write(self):
        self.assertTrue(ast.parse(SCRIPT.read_text(),
                                  feature_version=(3,9)).body)
        self.assertNotIn('printer.cfg',repr(m.SHARED_SOURCES))
        self.assertNotIn('SAVE_VARIABLE VARIABLE=',SCRIPT.read_text())

if __name__=='__main__':unittest.main()
