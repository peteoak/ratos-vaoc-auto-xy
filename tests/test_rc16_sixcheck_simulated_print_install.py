"""Source-pinned six-checkpoint 5x20 IDEX simulated-print installer tests.

All system actions mocked; real printer configuration, offsets and postprint
observer are never edited by these offline tests.
"""
import ast
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest
ROOT=Path(__file__).resolve().parents[1]
PATH=ROOT/'scripts/rc16_sixcheck_simulated_print_install.py'
spec=importlib.util.spec_from_file_location('rc16_sixcheck_installer',PATH)
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

def previous_pr77_camera_source(current_bytes):
    """Restore the exact PR77 source by reversing this camera-worker init."""
    source=current_bytes.decode()
    start=source.index("        # The real camera worker uses count and two diagnostic timestamps.")
    end=source.index("        self.directory=directory",start)
    original=("        fields=('report','directory','phase','deadline','temp_guard_active',\n"
              "                'active','delta','base','count','camera_diagnostics_enabled')\n"
              "        attrs={key:getattr(self,key,missing) for key in fields}\n"
              "        entered=False\n")
    return (source[:start]+original+source[end:]).encode()

def previous_sixcheck_source(repaired_bytes):
    """Obtain historical PR76 exact source without modifying immutable installer.

    Revert only the two attribute-lifecycle changes made for real printer
    AttributeError, so the old source-pinned installer remains regression
    tested against its original six-checkpoint Git blob.
    """
    source=repaired_bytes.decode()
    start=source.index(
        "        # These fields belong to the normal AUTO_XY_GATE run lifecycle.")
    end=source.index("        entered=False",start)
    old=("        attrs={k:getattr(self,k) for k in\n"
         "               ('report','directory','phase','deadline','temp_guard_active',\n"
         "                'active','delta','base','count','camera_diagnostics_enabled')}\n")
    source=source[:start]+old+source[end:]
    updated=("            for key,value in attrs.items():\n"
             "                if value is missing:\n"
             "                    if hasattr(self,key):\n"
             "                        delattr(self,key)\n"
             "                else:\n"
             "                    setattr(self,key,value)")
    assert source.count(updated)==1
    return source.replace(updated,
        "            for k,v in attrs.items():setattr(self,k,v)").encode()

class SixCheckpointUpgrade(unittest.TestCase):
    def setUp(self):
        t=TemporaryDirectory();self.addCleanup(t.cleanup)
        root=Path(t.name)
        self.base=root/'auto_xy';self.backups=root/'private'
        (self.base/'klipper').mkdir(parents=True)
        (self.base/'workers').mkdir(parents=True)
        self.backups.mkdir()
        previous=m.BASE,m.BACKUPS,m.SOURCES
        m.BASE,m.BACKUPS=self.base,self.backups
        self.addCleanup(setattr,m,'BASE',previous[0])
        self.addCleanup(setattr,m,'BACKUPS',previous[1])
        self.addCleanup(setattr,m,'SOURCES',previous[2])
        m.LAST_RECEIPT=None
        handoff=(ROOT/'src/auto_xy_ratos_handoff_rc16_postprint_sdreset_rc16.py').read_bytes()
        worker=(ROOT/'src/tools/rc16_postprint_inline_lifecycle_rc16.py').read_bytes()
        self.assertIn(m.blob(handoff),m.HANDOFF_BLOBS)
        self.assertEqual(m.blob(worker),m.WORKER_BLOB)
        (self.base/'klipper/auto_xy_ratos_handoff_rc16.py').write_bytes(handoff)
        (self.base/'workers/rc16_postprint_terminal_lab.py').write_bytes(worker)
        for name,digest in m.OTHER_PR67_MODULES.items():
            source=(ROOT/'src'/(
                'auto_xy_postprint_operator_trial_rc16_thermal_matched.py'
                if name=='auto_xy_postprint_rc16.py' else name)).read_bytes()
            self.assertEqual(m.blob(source),digest)
            (self.base/'klipper'/name).write_bytes(source)
        self.gate=self.base/'klipper/auto_xy_gate.py'
        self.offsets=root/'saved_offsets.cfg'
        self.offsets.write_bytes(b'idex_xoffset=-0.127329409629779')
        self.cfg=root/'printer.cfg';self.cfg.write_bytes(b'[include RatOS.cfg]\n')
        self.mocks=[
            patch.object(m,'live',side_effect=lambda expect_new=False:{
                'status':'FINAL_ONLY_NATIVE_HOOK_IDLE_GUARDED'}),
            patch.object(m,'running',return_value={
                'MainPID':'77','InvocationID':'a'*32,
                'ActiveState':'active','SubState':'running'}),
            patch.object(m,'sudo_auth',return_value=None),
            patch.object(m,'restart',side_effect=lambda before,expect_new:{
                'status':'FINAL_ONLY_NATIVE_HOOK_IDLE_GUARDED'}),
        ]
        for thing in self.mocks:
            thing.start();self.addCleanup(thing.stop)

    def test_four_known_original_gates_install_and_restore(self):
        baselines=(
            'src/auto_xy_gate_rc16_chamber_elapsed_evidence.py',
            'src/auto_xy_gate_rc16_recovery_chamber_elapsed_evidence.py',
            'src/auto_xy_gate_rc16_repeatability_no_write.py',
            'src/auto_xy_gate_rc16_recovery_repeatability_no_write.py',
        )
        for variant,(new_source,installed,oldblob,newblob) in enumerate(m.GATE_VARIANTS):
            with self.subTest(variant=variant):
                prior=(ROOT/baselines[variant]).read_bytes()
                updated=previous_sixcheck_source(previous_pr77_camera_source((ROOT/new_source).read_bytes()))
                self.assertEqual(m.blob(prior),oldblob)
                self.assertEqual(m.blob(updated),newblob)
                self.gate.write_bytes(prior)
                m.select_gate_variant()
                self.assertEqual(m.inspect()['status'],
                                 'READY_FOR_SIXCHECK_SIMULATED_TEST')
                self.assertEqual(m.inspect()['files'],1)
                with patch.object(m,'downloads',return_value={
                        'auto_xy_gate.py':updated}):
                    result=m.install()
                self.assertEqual(result['status'],'NEW_RUNTIME_VERIFIED')
                self.assertEqual(result['patched_component'],
                                 'sixcheck_simulated_print_gate_only')
                self.assertEqual(self.gate.read_bytes(),updated)
                receipt=Path(result['receipt'])
                self.assertEqual(receipt.parent.stat().st_mode&0o777,0o700)
                self.assertEqual(receipt.stat().st_mode&0o777,0o600)
                self.assertEqual(len(json.loads(receipt.read_text())['files']),1)
                self.assertEqual(m.inspect()['status'],
                                 'SIMULATED_PRINT_SIXCHECK_RUNTIME_VERIFIED')
                rolled=m.rollback(str(receipt))
                self.assertEqual(rolled['status'],'ORIGINAL_RUNTIME_VERIFIED')
                self.assertEqual(self.gate.read_bytes(),prior)
                self.assertEqual(self.cfg.read_bytes(),b'[include RatOS.cfg]\n')
                self.assertEqual(self.offsets.read_bytes(),
                                 b'idex_xoffset=-0.127329409629779')

    def test_unknown_original_refused(self):
        self.gate.write_bytes(b'#custom')
        with self.assertRaisesRegex(m.Refuse,
                                    'UNKNOWN_INSTALLED_CONTROLLER_VARIANT'):
            m.select_gate_variant()
        self.assertEqual(list(self.backups.iterdir()),[])

    def test_restart_failure_restores_original(self):
        old=(ROOT/'src/auto_xy_gate_rc16_chamber_elapsed_evidence.py').read_bytes()
        updated=previous_sixcheck_source(previous_pr77_camera_source((ROOT/'src/auto_xy_gate_rc16_simulated_print_sixcheck.py').read_bytes()))
        self.gate.write_bytes(old);m.select_gate_variant()
        calls=[]
        def fail_then_restore(before,expect_new):
            calls.append(expect_new)
            if len(calls)==1:raise m.Refuse('SIMULATED_KLIPPER_RESTART_FAILURE')
            return {'status':'ORIGINAL_RC16_IDLE_GUARDED'}
        with patch.object(m,'downloads',return_value={
            'auto_xy_gate.py':updated}),\
             patch.object(m,'restart',side_effect=fail_then_restore):
            with self.assertRaisesRegex(m.Refuse,
                                        'INSTALL_REFUSED_ORIGINAL_RUNTIME_RESTORED'):
                m.install()
        self.assertEqual(calls,[True,False])
        self.assertEqual(self.gate.read_bytes(),old)

    def test_python39_and_one_source_only(self):
        self.assertTrue(ast.parse(PATH.read_text(),feature_version=(3,9)).body)
        self.assertEqual(len(m.SHARED_SOURCES),0)
        self.assertEqual(len(m.GATE_VARIANTS),4)
        self.assertTrue(all(x[1]=='auto_xy_gate.py' for x in m.GATE_VARIANTS))
        self.assertNotIn('SAVE_VARIABLE VARIABLE=idex_',PATH.read_text())

if __name__=='__main__':unittest.main()
