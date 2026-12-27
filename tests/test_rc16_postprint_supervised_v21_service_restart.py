"""v2.1 independent service generation, source-pinned end-to-end acceptance.

All systemctl, sudo, Moonraker and service calls are synthetic; source I/O
uses disposable throwaway directories. No printer, camera or G-code calls.
"""
import ast
from pathlib import Path
import sys
import unittest
from subprocess import CompletedProcess,TimeoutExpired
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'src'),str(ROOT/'tests')]
import importlib.util
spec=importlib.util.spec_from_file_location('supervised_v21',
    ROOT/'scripts/rc16_postprint_supervised_v21.py')
v21=importlib.util.module_from_spec(spec)
spec.loader.exec_module(v21)
import test_rc16_postprint_file_adapter_transaction as fixture
import test_rc16_postprint_runtime_release_gate as gate_fixture


def unit(pid,inv,active='active',sub='running'):
    return {'MainPID':str(pid),'InvocationID':inv,
            'ActiveState':active,'SubState':sub}


class ServiceHarness:
    def __init__(self,original=100):
        self.pid=original
        self.inv='a'*32
        self.restarts=0
        self.exit_codes={}
        self.throw_on={}
        self.show_calls=0
        self.raw_commands=[]
        self.disable_generation=False
        self.never_active=False
        self.stop_on=set()
        self.active=True

    def info(self):
        self.show_calls+=1
        if not self.active:
            return unit(0,'',active='inactive',sub='dead')
        return unit(self.pid,self.inv,
                    'failed' if self.never_active else 'active',
                    'failed' if self.never_active else 'running')

    def run(self,command,**kwargs):
        self.raw_commands.append(list(command))
        from subprocess import CompletedProcess
        if 'show' in command:
            vals=self.info()
            output=''.join(k+'='+str(v)+'\n' for k,v in vals.items()).encode()
            return CompletedProcess(command,0,output,b'')
        if 'restart' in command and '-l' not in command:
            self.restarts+=1
            if self.restarts in self.stop_on:
                self.active=False
                self.pid=0
                self.inv=''
            elif not self.disable_generation:
                self.active=True
                self.pid+=100
                self.inv=('%032x'%self.pid)
            if self.restarts in self.throw_on:
                raise self.throw_on[self.restarts]
            return CompletedProcess(command,self.exit_codes.get(self.restarts,0),
                                    b'',b'')
        if '-l' in command:
            return CompletedProcess(command,0,b'',b'')
        raise AssertionError('Unreviewed subprocess command')


class StandaloneV21ServiceTests(unittest.TestCase):
    def setUp(self):
        self.modules=v21.install_bundled_libraries()
        self.fake=ServiceHarness()
        self.fake_original=v21.ROOTS
        self._patches=[
            patch.object(v21.subprocess,'run',side_effect=self.fake.run),
            patch.object(v21.shutil,'which',
                         side_effect=lambda name:'/usr/bin/'+name),
        ]
        for patched in self._patches:
            patched.start()
            self.addCleanup(patched.stop)
        v21._RESTART_HISTORY.clear()

    def test_exact_six_bundled_sources_py39(self):
        code=(ROOT/'scripts/rc16_postprint_supervised_v21.py').read_text()
        self.assertTrue(ast.parse(code,feature_version=(3,9)).body)
        self.assertEqual(len(v21.BUNDLED_SOURCES),6)
        for name,source in v21.BUNDLED_SOURCES.items():
            self.assertEqual(v21.git_blob(source.encode()),
                             v21.BUNDLED_HASHES[name])
            self.assertTrue(ast.parse(source,feature_version=(3,9)).body)
        self.assertEqual(v21.BUNDLED_SOURCE_COMMIT,
                         '2db02f73e3aa0d0730fbb2eb7e7e89c2f5f7eeb8')

    def test_normal_restart_requires_real_new_service_generation(self):
        v21._restart()
        self.assertEqual(self.fake.restarts,1)
        self.assertGreaterEqual(self.fake.show_calls,3)
        self.assertTrue(v21._RESTART_HISTORY[-1]['service_generation_verified'])
        self.assertFalse(v21._RESTART_HISTORY[-1]['reconciled'])

    def test_nonzero_systemctl_return_does_not_prevent_proven_new_runtime(self):
        self.fake.exit_codes={1:1}
        v21._restart()
        report=v21._RESTART_HISTORY[-1]
        self.assertTrue(report['reconciled'])
        self.assertEqual(report['command_status'],
                         'KLIPPER_RESTART_NONZERO_EXIT_1')
        self.assertTrue(report['service_generation_verified'])

    def test_timeout_with_new_generation_is_independently_reconciled(self):
        self.fake.throw_on={1:TimeoutExpired(['private','systemctl'],45)}
        v21._restart()
        report=v21._RESTART_HISTORY[-1]
        self.assertEqual(report['command_status'],'KLIPPER_RESTART_TIMEOUT')
        self.assertTrue(report['reconciled'])

    def test_zero_exit_without_generation_must_never_report_success(self):
        self.fake.disable_generation=True
        with patch.object(v21,'SERVICE_GENERATION_TIMEOUT',0.01),\
             patch.object(v21.time,'sleep',return_value=None):
            with self.assertRaisesRegex(v21.InstallerRefused,
                                        'KLIPPER_RESTART_NO_NEW_SERVICE_GENERATION'):
                v21._restart()
        self.assertFalse(v21._RESTART_HISTORY[-1]['service_generation_verified'])
        self.assertEqual(self.fake.restarts,1)

    def test_nonzero_and_no_new_generation_retains_specific_safe_code(self):
        self.fake.disable_generation=True
        self.fake.exit_codes={1:5}
        with patch.object(v21,'SERVICE_GENERATION_TIMEOUT',0.01),\
             patch.object(v21.time,'sleep',return_value=None):
            with self.assertRaisesRegex(v21.InstallerRefused,
                                        'KLIPPER_RESTART_NONZERO_EXIT_5'):
                v21._restart()
        self.assertFalse(v21._RESTART_HISTORY[-1]['reconciled'])

    def test_unavailable_baseline_refuses_without_restart(self):
        self.fake.pid=0
        with self.assertRaisesRegex(
                v21.InstallerRefused,'KLIPPER_RESTART_BASELINE_NOT_RUNNING'):
            v21._restart()
        self.assertEqual(self.fake.restarts,0)

    def test_readonly_check_service_baseline_no_restart(self):
        self.assertEqual(v21._service_baseline()['pid'],100)
        self.assertEqual(self.fake.restarts,0)
        self.assertTrue(all('restart' not in c or '-l' in c
                            for c in self.fake.raw_commands))


class FullSourceInstallIntegration(unittest.TestCase):
    def setUp(self):
        self.fi=fixture.ActualFileAdapterTests('test_python39_source')
        self.fi.setUp()
        self.addCleanup(self.fi.doCleanups)
        self.oldroots=v21.ROOTS
        v21.ROOTS=self.fi.roots
        self.addCleanup(setattr,v21,'ROOTS',self.oldroots)
        self.modules=v21.install_bundled_libraries()
        pins=self.modules['auto_xy_postprint_pinned_sources_rc16']
        self.candidate={p:(ROOT/p).read_bytes() for p in pins.SOURCES}
        self.fake=ServiceHarness()
        self.cancellation_bad=False
        def snapshot():
            on=(self.fi.roots['extras']/'auto_xy_postprint_rc16.py').is_symlink()
            runtime,info=gate_fixture.healthy(postprint=on)
            if on and self.cancellation_bad:
                runtime['auto_xy_postprint_rc16']['cancel_entry_guard_healthy']=False
            return runtime,info
        self._patches=[
            patch.object(v21,'_snapshot',side_effect=snapshot),
            patch.object(v21,'_fetch_candidate',return_value=self.candidate),
            patch.object(v21,'_service_permission',return_value=True),
            patch.object(v21.shutil,'which',
                         side_effect=lambda n:'/usr/bin/'+n),
            patch.object(v21.subprocess,'run',side_effect=self.fake.run)
        ]
        for pt in self._patches:
            pt.start()
            self.addCleanup(pt.stop)
        v21._RESTART_HISTORY.clear()

    def test_reconciled_nonzero_installs_only_when_full_loaded_guards_pass(self):
        self.fake.exit_codes={1:1}
        result=v21._install()
        self.assertEqual(result['status'],'NEW_RUNTIME_VERIFIED')
        self.assertEqual(self.fake.restarts,1)
        self.assertTrue(result['restart_proof'][0]['reconciled'])
        self.assertFalse(result['postprint_next_print_armed'])
        self.assertTrue(self.fi.cfg.read_bytes().endswith(
            b'[include auto_xy_postprint_rc16.cfg]\n'))
        self.assertEqual(self.fi.owner_secret.read_bytes(),
                         b'PRIVATE XY OFFSETS DO NOT TOUCH')

    def test_new_loaded_cancel_guard_failure_restores_original_after_nonzero(self):
        self.fake.exit_codes={1:1,2:1}
        self.cancellation_bad=True
        with patch.object(v21,'READY_TIMEOUT',0.01),\
             patch.object(v21.time,'sleep',return_value=None):
            with self.assertRaises(v21.InstallationFailure) as caught:
                v21._install()
        self.assertEqual(caught.exception.result['phase'],
                         'ORIGINAL_RUNTIME_VERIFIED')
        self.assertEqual(self.fake.restarts,2)
        self.assertTrue(all(k['service_generation_verified']
                            for k in caught.exception.result['restart_proof']))
        self.assertEqual(self.fi.cfg.read_bytes(),self.fi.original_cfg)
        self.assertFalse((self.fi.roots['extras']/'auto_xy_postprint_rc16.py').is_symlink())

    def test_initial_failed_restart_stops_unit_recovery_starts_original_again(self):
        self.fake.stop_on={1}
        self.fake.exit_codes={1:1}
        with patch.object(v21,'SERVICE_GENERATION_TIMEOUT',0.01),\
             patch.object(v21.time,'sleep',return_value=None):
            with self.assertRaises(v21.InstallationFailure) as caught:
                v21._install()
        self.assertEqual(caught.exception.result['phase'],
                         'ORIGINAL_RUNTIME_VERIFIED')
        self.assertEqual(self.fake.restarts,2)
        self.assertEqual(caught.exception.result['restart_proof'][0]['command_status'],
                         'KLIPPER_RESTART_NONZERO_EXIT_1')
        self.assertFalse(caught.exception.result['restart_proof'][0][
                         'service_generation_verified'])
        self.assertTrue(caught.exception.result['restart_proof'][1][
                        'service_generation_verified'])
        self.assertEqual(self.fi.cfg.read_bytes(),self.fi.original_cfg)

    def test_failed_service_generation_and_restore_proven_separately(self):
        self.fake.disable_generation=True
        with patch.object(v21,'SERVICE_GENERATION_TIMEOUT',0.01),\
             patch.object(v21.time,'sleep',return_value=None):
            with self.assertRaises(v21.InstallationFailure) as caught:
                v21._install()
        self.assertEqual(caught.exception.result['phase'],
                         'ORIGINAL_RUNTIME_NOT_VERIFIED')
        self.assertEqual(caught.exception.result['source_state'],
                         'ORIGINAL_HASHES_VERIFIED')
        self.assertEqual(self.fake.restarts,2)
        self.assertEqual(self.fi.cfg.read_bytes(),self.fi.original_cfg)


if __name__=='__main__':unittest.main()
