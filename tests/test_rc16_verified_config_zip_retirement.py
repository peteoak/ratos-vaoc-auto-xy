"""Offline safe-backup cleanup tests; never run against a live printer."""
import hashlib
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]/'scripts'


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name,ROOT/filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pi = load('rc16_verified_retire_pi','rc16_retire_archived_config_zips.py')
pc = load('rc16_verified_retire_pc','rc16_pc_verified_zip_retirement.py')


class ExactConfigZipRetirement(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)/'pi'
        self.cfg = self.home/pi.CONFIG_REL
        self.cfg.mkdir(parents=True)
        (self.home/pi.ROLLBACK_REL).mkdir(parents=True)
        self.contents = {
            'config-20261023-183344.zip':b'first-preserved-by-PC',
            'config-20261023-182815.zip':b'second-preserved-by-PC',
        }
        self.proof = {'schema':1,'policy':'verified-PC-four-group-archive',
                      'files':{n:{'bytes':len(content),
                                  'sha256':hashlib.sha256(content).hexdigest()}
                               for n,content in self.contents.items()}}
        self.patch = patch.object(pi,'EXPECTED',{n:len(v) for n,v in self.contents.items()})
        self.patch.start()
        self.addCleanup(self.patch.stop)
        for n,v in self.contents.items():
            (self.cfg/n).write_bytes(v)
        (self.cfg/'config-20261023-182734.zip').write_bytes(b'UNARCHIVED_KEEP')
        (self.cfg/'auto_xy_recommission_rc16_macros.cfg').write_bytes(b'ACTIVE_KEEP')
        (self.cfg/'AutoXY_Nozzle_Detection_Images.zip').write_bytes(b'DIAGNOSTICS_KEEP')

    def test_exact_retirement_preserves_every_other_file(self):
        proof = pi.load_proof(json.dumps(self.proof).encode())
        self.assertEqual(len(pi.preflight(self.home,proof,safety=lambda:None)),2)
        self.assertEqual(list((self.home/pi.ROLLBACK_REL).iterdir()),[])
        record, removed = pi.retire(self.home,proof,safety=lambda:None)
        self.assertEqual(set(removed),set(self.contents))
        self.assertTrue(record.is_file())
        for name in self.contents:
            self.assertFalse((self.cfg/name).exists())
        self.assertEqual((self.cfg/'config-20261023-182734.zip').read_bytes(),b'UNARCHIVED_KEEP')
        self.assertEqual((self.cfg/'auto_xy_recommission_rc16_macros.cfg').read_bytes(),b'ACTIVE_KEEP')
        self.assertEqual((self.cfg/'AutoXY_Nozzle_Detection_Images.zip').read_bytes(),b'DIAGNOSTICS_KEEP')

    def test_changed_original_refuses_before_unlink(self):
        (self.cfg/'config-20261023-183344.zip').write_bytes(b'changed')
        with self.assertRaises(pi.Refuse):
            pi.retire(self.home,self.proof,safety=lambda:None)
        self.assertTrue(all((self.cfg/n).exists() for n in self.contents))

    def test_modified_same_size_refuses_digest(self):
        name='config-20261023-183344.zip'
        (self.cfg/name).write_bytes(b'X'*len(self.contents[name]))
        with self.assertRaisesRegex(pi.Refuse,'differs'):
            pi.retire(self.home,self.proof,safety=lambda:None)

    def test_symlink_refused(self):
        path=self.cfg/'config-20261023-183344.zip'
        path.unlink()
        path.symlink_to(self.cfg/'config-20261023-182815.zip')
        with self.assertRaises(pi.Refuse):
            pi.retire(self.home,self.proof,safety=lambda:None)
        self.assertTrue(path.is_symlink())

    def test_hardlink_refused(self):
        path=self.cfg/'config-20261023-183344.zip'
        os.link(path,self.cfg/'hardlinked-copy')
        with self.assertRaises(pi.Refuse):
            pi.retire(self.home,self.proof,safety=lambda:None)

    def test_busy_or_fault_refuses_before_receipt(self):
        def busy(): raise pi.Refuse('not idle')
        with self.assertRaisesRegex(pi.Refuse,'not idle'):
            pi.retire(self.home,self.proof,safety=busy)
        self.assertEqual(list((self.home/pi.ROLLBACK_REL).iterdir()),[])

    def test_proof_extra_file_refused(self):
        proof=json.loads(json.dumps(self.proof))
        proof['files']['config-20261023-182734.zip']={'bytes':14,'sha256':'0'*64}
        with self.assertRaisesRegex(pi.Refuse,'Unrecognized'):
            pi.load_proof(json.dumps(proof).encode())

    def test_pc_rejects_missing_archive_member(self):
        with tempfile.TemporaryDirectory() as folder:
            manifest=Path(folder)/'retained-config-zips.manifest.json'
            manifest.write_text(json.dumps({'group':'retained-config-zips','entries':{}}))
            with patch.object(pc.backup,'verify_local',return_value=True):
                with self.assertRaisesRegex(pc.Refuse,'lacks exact original'):
                    pc.pc_proof(folder)

    def test_pc_transport_uses_stdin_and_only_allowlisted_action(self):
        calls=[]
        def runner(argv,**kwargs):
            calls.append((argv,kwargs))
            class Result:
                stdout=b'PRECHECK PASS\n'
                stderr=b''
                returncode=0
            return Result()
        pc.remote_action('RatOS.local','pi',self.proof,'check',run=runner)
        self.assertEqual(len(calls),1)
        argv, opts=calls[0]
        self.assertEqual(argv[-1],'python3 -B '+pc.REMOTE+' check')
        self.assertEqual(json.loads(opts['input']),self.proof)


if __name__=='__main__':
    unittest.main()
