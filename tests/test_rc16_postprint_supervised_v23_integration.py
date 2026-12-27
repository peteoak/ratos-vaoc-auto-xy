"""v2.3 independent service generation, source-pinned end-to-end acceptance.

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
spec=importlib.util.spec_from_file_location('supervised_v23',
    ROOT/'scripts/rc16_postprint_supervised_v23.py')
v23=importlib.util.module_from_spec(spec)
spec.loader.exec_module(v23)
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
        if len(command)>=2 and command[1]=='-v':
            return CompletedProcess(command,0,b'',b'')
        if '-l' in command:
            return CompletedProcess(command,0,b'',b'')
        raise AssertionError('Unreviewed subprocess command')


class StandaloneV23ServiceTests(unittest.TestCase):
    def setUp(self):
        self.modules=v23.install_bundled_libraries()
        self.fake=ServiceHarness()
        self.fake_original=v23.ROOTS
        self._patches=[
            patch.object(v23.subprocess,'run',side_effect=self.fake.run),
            patch.object(v23.shutil,'which',
                         side_effect=lambda name:'/usr/bin/'+name),
            patch.object(v23,'_interactive_tty_available',return_value=True),
        ]
        for patched in self._patches:
            patched.start()
            self.addCleanup(patched.stop)
        v23._RESTART_HISTORY.clear()

    def test_exact_six_bundled_sources_py39(self):
        code=(ROOT/'scripts/rc16_postprint_supervised_v23.py').read_text()
        self.assertTrue(ast.parse(code,feature_version=(3,9)).body)
        self.assertEqual(len(v23.BUNDLED_SOURCES),6)
        for name,source in v23.BUNDLED_SOURCES.items():
            self.assertEqual(v23.git_blob(source.encode()),
                             v23.BUNDLED_HASHES[name])
            self.assertTrue(ast.parse(source,feature_version=(3,9)).body)
        self.assertEqual(v23.BUNDLED_SOURCE_COMMIT,
                         '6e843f5d28dff7f460985fbf09df96eba9411bf6')

    def test_normal_restart_requires_real_new_service_generation(self):
        v23._restart()
        self.assertEqual(self.fake.restarts,1)
        self.assertGreaterEqual(self.fake.show_calls,3)
        self.assertTrue(v23._RESTART_HISTORY[-1]['service_generation_verified'])
        self.assertFalse(v23._RESTART_HISTORY[-1]['reconciled'])

    def test_nonzero_systemctl_return_does_not_prevent_proven_new_runtime(self):
        self.fake.exit_codes={1:1}
        v23._restart()
        report=v23._RESTART_HISTORY[-1]
        self.assertTrue(report['reconciled'])
        self.assertEqual(report['command_status'],
                         'KLIPPER_RESTART_NONZERO_EXIT_1')
        self.assertTrue(report['service_generation_verified'])

    def test_timeout_with_new_generation_is_independently_reconciled(self):
        self.fake.throw_on={1:TimeoutExpired(['private','systemctl'],45)}
        v23._restart()
        report=v23._RESTART_HISTORY[-1]
        self.assertEqual(report['command_status'],'KLIPPER_RESTART_TIMEOUT')
        self.assertTrue(report['reconciled'])

    def test_zero_exit_without_generation_must_never_report_success(self):
        self.fake.disable_generation=True
        with patch.object(v23,'SERVICE_GENERATION_TIMEOUT',0.01),\
             patch.object(v23.time,'sleep',return_value=None):
            with self.assertRaisesRegex(v23.InstallerRefused,
                                        'KLIPPER_RESTART_NO_NEW_SERVICE_GENERATION'):
                v23._restart()
        self.assertFalse(v23._RESTART_HISTORY[-1]['service_generation_verified'])
        self.assertEqual(self.fake.restarts,1)

    def test_nonzero_and_no_new_generation_retains_specific_safe_code(self):
        self.fake.disable_generation=True
        self.fake.exit_codes={1:5}
        with patch.object(v23,'SERVICE_GENERATION_TIMEOUT',0.01),\
             patch.object(v23.time,'sleep',return_value=None):
            with self.assertRaisesRegex(v23.InstallerRefused,
                                        'KLIPPER_RESTART_NONZERO_EXIT_5'):
                v23._restart()
        self.assertFalse(v23._RESTART_HISTORY[-1]['reconciled'])

    def test_unavailable_baseline_refuses_without_restart(self):
        self.fake.pid=0
        with self.assertRaisesRegex(
                v23.InstallerRefused,'KLIPPER_RESTART_BASELINE_NOT_RUNNING'):
            v23._restart()
        self.assertEqual(self.fake.restarts,0)

    def test_readonly_check_service_baseline_no_restart(self):
        self.assertEqual(v23._service_baseline()['pid'],100)
        self.assertEqual(self.fake.restarts,0)
        self.assertTrue(all('restart' not in c or '-l' in c
                            for c in self.fake.raw_commands))


class FullSourceInstallIntegration(unittest.TestCase):
    def setUp(self):
        self.fi=fixture.ActualFileAdapterTests('test_python39_source')
        self.fi.setUp()
        self.addCleanup(self.fi.doCleanups)
        self.oldroots=v23.ROOTS
        v23.ROOTS=self.fi.roots
        self.addCleanup(setattr,v23,'ROOTS',self.oldroots)
        self.modules=v23.install_bundled_libraries()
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
            patch.object(v23,'_snapshot',side_effect=snapshot),
            patch.object(v23,'_fetch_candidate',return_value=self.candidate),
            patch.object(v23,'_service_permission',return_value=True),
            patch.object(v23.shutil,'which',
                         side_effect=lambda n:'/usr/bin/'+n),
            patch.object(v23,'_interactive_tty_available',return_value=True),
            patch.object(v23.subprocess,'run',side_effect=self.fake.run)
        ]
        for pt in self._patches:
            pt.start()
            self.addCleanup(pt.stop)
        v23._RESTART_HISTORY.clear()

    def test_readonly_full_check_without_tty_does_not_prompt(self):
        # The read-only check never uses interactive sudo.
        with patch.object(v23,'_interactive_tty_available',
                          return_value=False),\
             patch.object(v23,'_service_policy_readonly',return_value=True),\
             patch.object(v23,'_service_permission',
                          side_effect=AssertionError('NO_PASSWORD_ON_CHECK')):
            result=v23._check()
        self.assertEqual(result['status'],
                         'READY_FOR_OPERATOR_SUPERVISED_INSTALL')
        self.assertTrue(result[
            'interactive_sudo_authorization_required_at_install'])
        self.assertFalse(self.fi.roots['backups'].exists())
        self.assertEqual(self.fake.restarts,0)

    def test_denied_interactive_auth_refuses_before_source_backup(self):
        with patch.object(v23,'_service_permission',return_value=False):
            with self.assertRaises(v23.InstallationFailure) as caught:
                v23._install()
        self.assertEqual(caught.exception.result['phase'],'PRECHECK')
        self.assertFalse(self.fi.roots['backups'].exists())
        self.assertEqual(self.fake.restarts,0)
        self.assertEqual(self.fi.cfg.read_bytes(),self.fi.original_cfg)

    def test_manual_rollback_auth_denial_does_not_modify_installed_sources(self):
        installed=v23._install()
        before=self.fi.cfg.read_bytes()
        self.assertEqual(self.fake.restarts,1)
        with patch.object(v23,'_service_permission',return_value=False):
            with self.assertRaisesRegex(
                    v23.InstallerRefused,
                    'INTERACTIVE_SUDO_AUTHORIZATION_REFUSED_BEFORE_ROLLBACK'):
                v23._rollback(installed['receipt'],False)
        self.assertEqual(self.fi.cfg.read_bytes(),before)
        self.assertEqual(self.fake.restarts,1)
        self.assertTrue((self.fi.roots['extras']/
                         'auto_xy_postprint_rc16.py').is_symlink())

    def test_v23_real_staged_config_keeps_save_config_pid_and_offsets(self):
        # The actual v2.3 EMBEDDED file adapter must be tested, not merely
        # the updated standalone library on main.
        original=(b'# OWNER settings\n[heater_bed]\n'
                  b'sensor_type: Generic 3950\n'
                  b'#*# <---------------------- SAVE_CONFIG ---------------------->\n'
                  b'#*# [heater_bed]\n'
                  b'#*# control = pid\n'
                  b'#*# pid_Kp = 55.10\n'
                  b'#*# pid_Ki = 2.30\n'
                  b'#*# pid_Kd = 320.00\n'
                  b'#*# [probe]\n'
                  b'#*# z_offset = 0.0225\n')
        self.fi.original_cfg=original
        self.fi.cfg.write_bytes(original)
        out=v23._install()
        self.assertEqual(out['status'],'NEW_RUNTIME_VERIFIED')
        data=self.fi.cfg.read_bytes()
        marker=b'#*# <---------------------- SAVE_CONFIG ---------------------->'
        inc=b'[include auto_xy_postprint_rc16.cfg]'
        self.assertIn(inc,data)
        self.assertLess(data.index(inc),data.index(marker))
        self.assertEqual(data[data.index(marker):],original[original.index(marker):])
        self.assertEqual(data.count(b'#*# control = pid'),1)
        self.assertEqual(self.fi.owner_secret.read_bytes(),
                         b'PRIVATE XY OFFSETS DO NOT TOUCH')
        restored=v23._rollback(out['receipt'],False)
        self.assertEqual(restored['status'],'ORIGINAL_RUNTIME_VERIFIED')
        self.assertEqual(self.fi.cfg.read_bytes(),original)
        self.assertEqual(self.fake.restarts,2)

    def test_v23_source_only_bundle_equals_pinned_main_revision(self):
        import hashlib
        adapter=v23.BUNDLED_SOURCES['auto_xy_postprint_file_adapter_rc16']
        self.assertIn('def with_postprint_include(cfg):',adapter)
        self.assertIn('sha(with_postprint_include(cfg))',adapter)
        self.assertIn('with_postprint_include(self.before[CONFIG][0])',adapter)
        self.assertEqual(v23.BUNDLED_HASHES[
            'auto_xy_postprint_file_adapter_rc16'],
            v23.git_blob(adapter.encode('utf8')))
        self.assertEqual(v23.BUNDLED_SOURCE_COMMIT,
                         '6e843f5d28dff7f460985fbf09df96eba9411bf6')

    def test_reconciled_nonzero_installs_only_when_full_loaded_guards_pass(self):
        self.fake.exit_codes={1:1}
        result=v23._install()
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
        with patch.object(v23,'READY_TIMEOUT',0.01),\
             patch.object(v23.time,'sleep',return_value=None):
            with self.assertRaises(v23.InstallationFailure) as caught:
                v23._install()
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
        with patch.object(v23,'SERVICE_GENERATION_TIMEOUT',0.01),\
             patch.object(v23.time,'sleep',return_value=None):
            with self.assertRaises(v23.InstallationFailure) as caught:
                v23._install()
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
        with patch.object(v23,'SERVICE_GENERATION_TIMEOUT',0.01),\
             patch.object(v23.time,'sleep',return_value=None):
            with self.assertRaises(v23.InstallationFailure) as caught:
                v23._install()
        self.assertEqual(caught.exception.result['phase'],
                         'ORIGINAL_RUNTIME_NOT_VERIFIED')
        self.assertEqual(caught.exception.result['source_state'],
                         'ORIGINAL_HASHES_VERIFIED')
        self.assertEqual(self.fake.restarts,2)
        self.assertEqual(self.fi.cfg.read_bytes(),self.fi.original_cfg)



class InteractiveSudoContract(unittest.TestCase):
    def setUp(self):
        self.fake=ServiceHarness()
        self.libs=v23.install_bundled_libraries()

    def test_readonly_policy_check_never_authenticates(self):
        seen=[]
        def run(args,**kw):
            seen.append(args)
            return CompletedProcess(args,0,b'',b'')
        with patch.object(v23.shutil,'which',
                          side_effect=lambda n:'/usr/bin/'+n),\
             patch.object(v23.subprocess,'run',side_effect=run):
            self.assertTrue(v23._service_policy_readonly())
        self.assertEqual(seen,[['/usr/bin/sudo','-n','-l',
                                '/usr/bin/systemctl','restart','klipper']])
        self.assertNotIn('-v',seen[0])

    def test_install_password_auth_requires_actual_ssh_tty(self):
        with patch.object(v23,'_interactive_tty_available',return_value=False),\
             patch.object(v23.subprocess,'run',
                          side_effect=AssertionError('NEVER_RUN')):
            with self.assertRaisesRegex(
                    v23.InstallerRefused,'INTERACTIVE_SUDO_TTY_REQUIRED'):
                v23._service_permission()

    def test_actual_password_prompt_uses_sudo_v_with_terminal_streams(self):
        observed=[]
        def fake_auth(command,**kw):
            observed.append((command,kw))
            return CompletedProcess(command,0,b'',b'')
        with patch.object(v23,'_interactive_tty_available',return_value=True),\
             patch.object(v23.shutil,'which',
                          side_effect=lambda n:'/usr/bin/'+n),\
             patch.object(v23.subprocess,'run',side_effect=fake_auth):
            self.assertTrue(v23._service_permission())
        self.assertEqual(observed[0][0],['/usr/bin/sudo','-v'])
        self.assertIsNone(observed[0][1]['stdin'])
        self.assertIsNone(observed[0][1]['stdout'])
        self.assertIsNone(observed[0][1]['stderr'])

    def test_restart_command_exactly_sudo_systemctl_no_noninteractive_flag(self):
        commands=[]
        fake=ServiceHarness()
        def run(command,**kw):
            commands.append((command,kw))
            return fake.run(command,**kw)
        with patch.object(v23.shutil,'which',
                          side_effect=lambda n:'/usr/bin/'+n),\
             patch.object(v23.subprocess,'run',side_effect=run),\
             patch.object(v23.time,'sleep',return_value=None):
            v23._restart()
        restarts=[(a,k) for a,k in commands if 'restart' in a and '-l' not in a]
        self.assertEqual(len(restarts),1)
        a,k=restarts[0]
        self.assertEqual(a,['/usr/bin/sudo','/usr/bin/systemctl','restart','klipper'])
        self.assertNotIn('-n',a)
        self.assertIsNone(k['stdin'])
        self.assertIsNone(k['stdout'])
        self.assertIsNone(k['stderr'])

    def test_authentication_denied_returns_false(self):
        with patch.object(v23,'_interactive_tty_available',return_value=True),\
             patch.object(v23.shutil,'which',
                          side_effect=lambda n:'/usr/bin/'+n),\
             patch.object(v23.subprocess,'run',
                          return_value=CompletedProcess(['sudo','-v'],1,b'',b'')):
            self.assertFalse(v23._service_permission())

if __name__=='__main__':unittest.main()
