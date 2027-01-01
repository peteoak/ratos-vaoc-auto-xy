"""RC16 PR73 one-file postprint thermal-matching source installer regression.

No real printer commands, no real sudo, no source modification outside tmp.
"""
import ast
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest

ROOT=Path(__file__).resolve().parents[1]
SCRIPT=ROOT/'scripts/rc16_postprint_matched_temperature_upgrade.py'
spec=importlib.util.spec_from_file_location('postprint_temp_installer',SCRIPT)
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

class OneFileUpgrade(unittest.TestCase):
    def setUp(self):
        t=TemporaryDirectory();self.addCleanup(t.cleanup)
        self.base=Path(t.name)/'auto_xy'
        self.backups=Path(t.name)/'private'
        (self.base/'klipper').mkdir(parents=True)
        (self.base/'workers').mkdir()
        self.backups.mkdir()
        saved=(m.BASE,m.BACKUPS,m.SOURCES)
        m.BASE,m.BACKUPS=self.base,self.backups
        self.addCleanup(setattr,m,'BASE',saved[0])
        self.addCleanup(setattr,m,'BACKUPS',saved[1])
        self.addCleanup(setattr,m,'SOURCES',saved[2])
        m.LAST_RECEIPT=None
        for source,relative in [
            ('src/auto_xy_ratos_handoff_rc16_postprint_sdreset_rc16.py',
             'klipper/auto_xy_ratos_handoff_rc16.py'),
            ('src/tools/rc16_postprint_inline_lifecycle_rc16.py',
             'workers/rc16_postprint_terminal_lab.py')]:
            (self.base/relative).write_bytes((ROOT/source).read_bytes())
        for name,blob in m.OTHER_PR67_MODULES.items():
            data=(ROOT/'src'/name).read_bytes()
            self.assertEqual(m.blob(data),blob)
            (self.base/'klipper'/name).write_bytes(data)
        self.addon=self.base/'klipper/auto_xy_postprint_rc16.py'
        self.before=(ROOT/'tests/fixtures/rc16_pr73_addon_original.py').read_bytes()
        self.after=(ROOT/'src/auto_xy_postprint_operator_trial_rc16_thermal_matched.py').read_bytes()
        self.assertEqual(m.blob(self.before),m.PR73_ADDON[2])
        self.assertEqual(m.blob(self.after),m.PR73_ADDON[3])
        self.addon.write_bytes(self.before)
        self.gate=self.base/'klipper/auto_xy_gate.py'
        self.offset=Path(t.name)/'offsets.txt'
        self.offset.write_bytes(b'idex_xoffset=-0.127329409629779')
        self.cfg=Path(t.name)/'printer.cfg'
        self.cfg.write_bytes(b'[include RatOS.cfg]\n#*# SAVE_CONFIG\n')
        self.mocks=[
            patch.object(m,'live',side_effect=lambda expect_new=False:{
                'status':'FINAL_ONLY_NATIVE_HOOK_IDLE_GUARDED'}),
            patch.object(m,'running',return_value={
                'MainPID':'99','InvocationID':'a'*32,
                'ActiveState':'active','SubState':'running'}),
            patch.object(m,'sudo_auth',return_value=None),
            patch.object(m,'restart',side_effect=lambda old,expect_new:{
                'status':'FINAL_ONLY_NATIVE_HOOK_IDLE_GUARDED'}),
            patch.object(m,'downloads',
                         return_value={'auto_xy_postprint_rc16.py':self.after}),
        ]
        for pa in self.mocks:
            pa.start();self.addCleanup(pa.stop)

    def test_both_pr73_gate_variants_preserved_and_one_file_installed(self):
        for source in ('src/auto_xy_gate_rc16_chamber_elapsed_evidence.py',
                       'src/auto_xy_gate_rc16_recovery_chamber_elapsed_evidence.py'):
            with self.subTest(source=source):
                self.addon.write_bytes(self.before)
                original_gate=(ROOT/source).read_bytes()
                self.gate.write_bytes(original_gate)
                m.select_gate_variant()
                checked=m.inspect()
                self.assertEqual(checked['status'],
                                 'READY_FOR_MATCHED_POSTPRINT_TEMPERATURES')
                self.assertEqual(checked['files'],1)
                outcome=m.install()
                self.assertEqual(outcome['status'],'NEW_RUNTIME_VERIFIED')
                self.assertEqual(outcome['patched_component'],
                                 'matched_postprint_optional_addon_and_if_needed_chamber_gate')
                self.assertEqual(self.addon.read_bytes(),self.after)
                self.assertEqual(self.gate.read_bytes(),original_gate)
                self.assertEqual(m.inspect()['status'],
                                 'POSTPRINT_MATCHED_TEMPERATURES_RUNTIME_VERIFIED')
                receipt=Path(outcome['receipt'])
                self.assertEqual(receipt.parent.stat().st_mode&0o777,0o700)
                self.assertEqual(receipt.stat().st_mode&0o777,0o600)
                self.assertEqual(len(json.loads(receipt.read_text())['files']),1)
                self.assertEqual(m.rollback(str(receipt))['status'],
                                 'ORIGINAL_RUNTIME_VERIFIED')
                self.assertEqual(self.addon.read_bytes(),self.before)
                self.assertEqual(self.gate.read_bytes(),original_gate)
                self.assertEqual(self.cfg.read_bytes(),
                                 b'[include RatOS.cfg]\n#*# SAVE_CONFIG\n')
                self.assertEqual(self.offset.read_bytes(),
                                 b'idex_xoffset=-0.127329409629779')

    def test_one_call_upgrades_pr72_gate_and_addon_to_pr73_plus_match(self):
        original_addon=(ROOT/'tests/fixtures/rc16_pr72_addon_source.py').read_bytes()
        self.assertEqual(m.blob(original_addon),m.PR72_ADDON[2])
        for old_gate,new_gate in (
            ('src/auto_xy_gate_rc16_temperature_evidence.py',
             'src/auto_xy_gate_rc16_chamber_elapsed_evidence.py'),
            ('src/auto_xy_gate_rc16_recovery_temperature_evidence.py',
             'src/auto_xy_gate_rc16_recovery_chamber_elapsed_evidence.py')):
            with self.subTest(gate=old_gate):
                old_bytes=(ROOT/old_gate).read_bytes()
                updated_bytes=(ROOT/new_gate).read_bytes()
                self.gate.write_bytes(old_bytes)
                self.addon.write_bytes(original_addon)
                self.assertEqual(m.select_gate_variant(),
                                 'PR72_NEEDS_GATE_AND_POSTPRINT')
                self.assertEqual(len(m.SOURCES),2)
                with patch.object(m,'downloads',return_value={
                    'auto_xy_gate.py':updated_bytes,
                    'auto_xy_postprint_rc16.py':self.after}):
                    self.assertEqual(m.inspect()['status'],
                                     'READY_FOR_MATCHED_POSTPRINT_TEMPERATURES')
                    response=m.install()
                    self.assertEqual(response['status'],'NEW_RUNTIME_VERIFIED')
                    self.assertEqual(self.gate.read_bytes(),updated_bytes)
                    self.assertEqual(self.addon.read_bytes(),self.after)
                    self.assertEqual(len(json.loads(
                        Path(response['receipt']).read_text())['files']),2)
                    # A new invocation now sees PR73+matched source, so must
                    # rebuild the old TWO-file restore plan from the receipt.
                    self.assertEqual(m.select_gate_variant(),
                                     'PR73_POSTPRINT_ONLY')
                    self.assertEqual(m.inspect()['status'],
                                     'POSTPRINT_MATCHED_TEMPERATURES_RUNTIME_VERIFIED')
                    rolled=m.rollback(response['receipt'])
                    self.assertEqual(rolled['status'],'ORIGINAL_RUNTIME_VERIFIED')
                    self.assertEqual(rolled['files_restored'],2)
                    self.assertEqual(self.gate.read_bytes(),old_bytes)
                    self.assertEqual(self.addon.read_bytes(),original_addon)
                    self.assertEqual(self.offset.read_bytes(),
                                     b'idex_xoffset=-0.127329409629779')

    def test_unknown_gate_or_customized_addon_refused_before_backup(self):
        self.gate.write_bytes(b'#unknown')
        with self.assertRaisesRegex(m.Refuse,'UNRECOGNIZED_OR_PARTIAL_PR72_PR73_SOURCE_STATE'):
            m.select_gate_variant()
        self.gate.write_bytes((ROOT/'src/auto_xy_gate_rc16_chamber_elapsed_evidence.py').read_bytes())
        m.select_gate_variant()
        self.addon.write_bytes(b'#owner edit')
        with self.assertRaisesRegex(m.Refuse,'UNKNOWN_OWNER_MODIFIED_POSTPRINT_SOURCE'):
            m.inspect()
        self.assertEqual(list(self.backups.iterdir()),[])

    def test_new_service_restart_failure_rolls_back_original(self):
        self.gate.write_bytes((ROOT/'src/auto_xy_gate_rc16_chamber_elapsed_evidence.py').read_bytes())
        m.select_gate_variant()
        calls=[]
        def failure_once(old,expect_new):
            calls.append(expect_new)
            if len(calls)==1:raise m.Refuse('SIMULATED_RESTART_FAILURE')
            return {'status':'ORIGINAL_RC16_IDLE_GUARDED'}
        with patch.object(m,'restart',side_effect=failure_once):
            with self.assertRaisesRegex(m.Refuse,'ORIGINAL_RUNTIME_RESTORED'):
                m.install()
        self.assertEqual(calls,[True,False])
        self.assertEqual(self.addon.read_bytes(),self.before)

    def test_python39_and_exact_one_file_target(self):
        self.assertTrue(ast.parse(SCRIPT.read_text(),
                                  feature_version=(3,9)).body)
        self.assertEqual(len(m.PR73_ADDON),4)
        self.assertEqual(m.PR73_ADDON[1],'auto_xy_postprint_rc16.py')
        self.assertEqual(len(m.GATE_UPGRADES),2)
        self.assertNotIn('printer.cfg',repr(m.SOURCES))
        self.assertNotIn('SAVE_VARIABLE VARIABLE=',SCRIPT.read_text())

if __name__=='__main__':unittest.main()
