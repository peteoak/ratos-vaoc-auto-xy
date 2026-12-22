"""Real RC16 transformed file worker/terminal G-code integration tests.

No Klipper hardware or printer settings. Runs the exact proposed subprocess
worker with a bounded synthetic protected G-code source and then verifies the
result through the canonical RC16 worker's already-deployed verify/register
procedures.
"""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'/'tools'))
import rc16_prepare_worker as legacy
import rc16_postprint_terminal_lab as terminal

WORKER=ROOT/'src'/'tools'/'rc16_prepare_worker_postprint.py'


class EndToEndWorkerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.registry=self.root/'registry'
        self.registry.mkdir()
        self.filename='__AutoXY_RC16_'+'b'*24+'.gcode'
        self.path=self.root/self.filename
        self.original=self.root/'original_supervised.gcode'
        self.original.write_text('G90\nG1 X10 Y20\nEND_PRINT\n')
        self.source=(b'; processed by RatOS.PostProcessor 1.0.0 X idex\n'
            +b'; ratos_meta begin test\n'
            +terminal.MARKER+b'\n'
            +b'AUTOXY_PRINT_BEGIN BED_TEMP=85\n'
            +b'AUTOXY_PRINT_PREPARE\n'
            +b'AUTOXY_PRINT_CALIBRATE\n'
            +b'AUTOXY_PRINT_HOLD\n'
            +b'AUTOXY_PRINT_CHECK\n'
            +b'AUTOXY_PRINT_FINISH\n'
            +b'; ratos_meta end test\n'
            +b'G1 X10 Y20\nEND_PRINT\n')
        self.path.write_bytes(self.source)

    def run_worker(self,*args):
        proc=subprocess.run(
            [sys.executable,str(WORKER),*args,'--root',str(self.root),
             '--source',self.filename,'--registry',str(self.registry)],
            capture_output=True,timeout=20,check=False,text=True)
        self.assertEqual(proc.returncode,0,
                         'worker refused: '+proc.stderr)
        return json.loads(proc.stdout)

    def test_prepare_seal_verify_register_pipeline_original_untouched(self):
        before=self.original.read_bytes()
        result=self.run_worker('postprint_seal','--mode','independent')
        self.assertEqual(result['status'],'SEALED_NOT_AUTHORIZED')
        self.assertFalse(result['print_or_motion_authorized'])
        self.assertEqual(result['native_end_print_must_be_called'],True)
        self.assertIn(b'AUTOXY_POSTPRINT_SUCCESS_END TOKEN=',self.path.read_bytes())
        self.assertEqual(self.original.read_bytes(),before)
        proof=self.run_worker('verify','--mode','independent',
                              '--expected-sha256',
                              result['final_postprint_sha256'])
        self.assertTrue(proof['protected'])
        self.assertEqual(proof['sha256'],result['final_postprint_sha256'])
        self.assertEqual(proof['fingerprint'],result['verified_fingerprint'])
        registry=self.run_worker(
            'register','--mode','independent',
            '--expected-sha256',result['final_postprint_sha256'],
            '--original',self.original.name,
            '--source-sha256','a'*64)
        self.assertEqual(registry['status'],'REGISTERED_NOT_AUTHORIZED')
        self.assertEqual(self.original.read_bytes(),before)

    def test_unarmed_or_nonindependent_worker_call_refuses_without_rewriting(self):
        proc=subprocess.run(
            [sys.executable,str(WORKER),'postprint_seal',
             '--root',str(self.root),'--source',self.filename,
             '--mode','copy','--registry',str(self.registry)],
            capture_output=True,timeout=20,check=False,text=True)
        self.assertEqual(proc.returncode,2)
        self.assertEqual(self.path.read_bytes(),self.source)
        self.assertNotIn(b'AUTOXY_POSTPRINT_SUCCESS_END',self.path.read_bytes())

    def test_duplicate_seal_is_refused_with_original_sealed_source_retained(self):
        self.run_worker('postprint_seal','--mode','independent')
        original_sealed=self.path.read_bytes()
        proc=subprocess.run(
            [sys.executable,str(WORKER),'postprint_seal',
             '--root',str(self.root),'--source',self.filename,
             '--mode','independent','--registry',str(self.registry)],
            capture_output=True,timeout=20,check=False,text=True)
        self.assertEqual(proc.returncode,2)
        self.assertEqual(self.path.read_bytes(),original_sealed)


if __name__=='__main__':unittest.main()
