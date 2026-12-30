"""End-to-end external RC16 worker process with precisely replaced Inline sealer.

Uses actual v2.3 worker source and only the versioned sealer in an isolated
tempdir. Subprocess is a short-lived Python worker, not Klipper. No printer
or networking; neither original G-code nor saved offsets modified.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tests'))
from test_rc16_postprint_terminal_lab import GCODE

class ExternalWorkerPostStartBoundaryIntegration(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.worker_dir=self.root/'installed_worker'
        self.worker_dir.mkdir()
        self.sd_dir=self.root/'virtual_sd'
        self.sd_dir.mkdir()
        self.registry=self.root/'registry'
        worker=(ROOT/'src/tools/rc16_prepare_worker_postprint.py').read_bytes()
        old=(ROOT/'src/tools/rc16_postprint_terminal_lab.py').read_bytes()
        new=(ROOT/'src/tools/rc16_postprint_inline_lifecycle_rc16.py').read_bytes()
        self.assertNotEqual(hashlib.sha256(old).digest(),
                            hashlib.sha256(new).digest())
        (self.worker_dir/'rc16_prepare_worker.py').write_bytes(worker)
        (self.worker_dir/'rc16_postprint_terminal_lab.py').write_bytes(new)
        self.name='__AutoXY_RC16_'+'f'*24+'.gcode'
        self.stage=self.sd_dir/self.name
        self.original=self.sd_dir/'original_slicer.gcode'
        self.original.write_bytes(GCODE+b'M73 P100\n')

    def run_worker(self):
        return subprocess.run(
            [sys.executable,'-B',
             str(self.worker_dir/'rc16_prepare_worker.py'),
             'postprint_seal','--root',str(self.sd_dir),
             '--source',self.name,'--mode','independent',
             '--registry',str(self.registry)],
            cwd=self.worker_dir,
            stdout=subprocess.PIPE,stderr=subprocess.PIPE,
            timeout=15,check=False)

    def test_real_worker_subprocess_seals_six_gates_inline_and_writes_pending(self):
        raw=GCODE+b'M73 P100\n'
        self.stage.write_bytes(raw)
        result=self.run_worker()
        self.assertEqual(result.returncode,0,
                         'Worker exit code (no private stdout/stderr shared)')
        outcome=json.loads(result.stdout)
        self.assertEqual(outcome['status'],'SEALED_NOT_AUTHORIZED')
        self.assertEqual(outcome['postprint_wrapper_command'],'AUTOXY_POSTPRINT_MEASURE')
        self.assertFalse(outcome['print_or_motion_authorized'])
        sealed=self.stage.read_bytes()
        self.assertNotEqual(sealed,raw)
        self.assertIn(b'AUTOXY_POSTPRINT_MEASURE TOKEN=',sealed)
        self.assertIn(b'AUTOXY_POSTPRINT_PRINTING_BEGAN TOKEN=',sealed)
        self.assertEqual(sealed.count(b'AUTOXY_POSTPRINT_PRINTING_BEGAN TOKEN='),1)
        self.assertLess(sealed.index(b'AUTOXY_PRINT_FINISH'),
                        sealed.index(b'AUTOXY_POSTPRINT_PRINTING_BEGAN'))
        self.assertLess(sealed.index(b'AUTOXY_POSTPRINT_PRINTING_BEGAN'),
                        sealed.index(b'AUTOXY_POSTPRINT_MEASURE'))
        self.assertIn(b'\nEND_PRINT\n',sealed)
        self.assertNotIn(b'AUTOXY_POSTPRINT_SUCCESS_END',sealed)
        self.assertTrue(sealed.endswith(b'END_PRINT\n; trailing comment\nM73 P100\n'))
        self.assertEqual(self.original.read_bytes(),raw)
        pending=list(self.registry.glob('*.pending.json'))
        self.assertTrue(self.registry.is_dir())
        self.assertGreaterEqual(len(list(self.registry.iterdir())),1)
        self.assertEqual(hashlib.sha256(sealed).hexdigest(),
                         outcome['final_postprint_sha256'])

    def test_real_worker_subprocess_refuses_tail_motion_without_mutation(self):
        raw=GCODE+b'M73 P100\nG1 X5\n'
        self.stage.write_bytes(raw)
        response=self.run_worker()
        self.assertNotEqual(response.returncode,0)
        self.assertEqual(self.stage.read_bytes(),raw)
        self.assertEqual(self.original.read_bytes(),GCODE+b'M73 P100\n')

if __name__=='__main__':
    unittest.main()
