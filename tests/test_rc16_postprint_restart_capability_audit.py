"""Offline proof restart capability probe cannot restart Klipper or change files."""
import importlib.util
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch
import subprocess

PATH=Path(__file__).resolve().parents[1]/'scripts/rc16_postprint_restart_capability_audit.py'
spec=importlib.util.spec_from_file_location('rc16_service_probe',PATH)
probe=importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


class RestartCapabilityAuditTests(unittest.TestCase):
    def test_no_restart_or_privileged_write_is_invoked(self):
        commands=[]
        def cmd(argv,**kwargs):
            commands.append(argv)
            self.assertNotIn('restart', argv[:2])
            # sudo -n -l asks whether a restart *would* be allowed but does
            # not execute the target command. Keep explicit verification.
            if 'restart' in argv:
                self.assertEqual(argv[0],'/usr/bin/sudo')
                self.assertEqual(argv[1:3],['-n','-l'])
            self.assertEqual(kwargs['stdin'],subprocess.DEVNULL)
            self.assertEqual(kwargs['timeout'],probe.TIMEOUT)
            return subprocess.CompletedProcess(args=argv,returncode=0,
                                               stdout=b'private',stderr=b'secret')
        def which(name):
            return '/usr/bin/'+name
        with patch.object(probe.shutil,'which',side_effect=which),\
                patch.object(probe.subprocess,'run',side_effect=cmd):
            result=probe.audit()
        self.assertEqual(len(commands),3)
        self.assertTrue(result['service_was_not_restarted'])
        self.assertTrue(result['no_printer_actions_sent'])
        self.assertTrue(result['config_and_saved_offsets_untouched'])
        self.assertNotIn('private',json.dumps(result))
        self.assertNotIn('secret',json.dumps(result))
        self.assertTrue(result['sudo_noninteractive_restart_permission']['executed'])

    def test_missing_sudo_is_reported_without_restarting(self):
        def which(name):
            return '/usr/bin/systemctl' if name=='systemctl' else None
        with patch.object(probe.shutil,'which',side_effect=which),\
                patch.object(probe.subprocess,'run') as subprocess_run:
            subprocess_run.return_value=subprocess.CompletedProcess(
                args=[],returncode=0)
            info=probe.audit()
        self.assertFalse(info['sudo_available'])
        self.assertFalse(info['sudo_noninteractive_restart_permission']['executed'])
        self.assertEqual(subprocess_run.call_count,2)

    def test_sudo_nopasswd_policy_denial_not_claimed_as_proven_cause(self):
        def which(name):
            return '/usr/bin/'+name
        def fake(argv,**kwargs):
            return subprocess.CompletedProcess(args=argv,
                returncode=1 if argv[0].endswith('/sudo') else 0)
        with patch.object(probe.shutil,'which',side_effect=which),\
             patch.object(probe.subprocess,'run',side_effect=fake):
            info=probe.audit()
        self.assertEqual(info['sudo_noninteractive_restart_permission']['return_code'],1)
        self.assertIn('does NOT prove',info['interpretation'])
        self.assertTrue(info['old_beta_installer_suspended'])

    def test_process_timeout_or_exec_error_never_raises(self):
        with patch.object(probe.subprocess,'run',
                          side_effect=subprocess.TimeoutExpired(['sudo'],5)):
            obj=probe._run_readonly(['sudo','-n','-l'])
        self.assertFalse(obj['executed'])
        self.assertEqual(obj['error_type'],'TimeoutExpired')

    def test_script_is_syntax_compatible_with_rat_os_python39(self):
        import ast
        text=PATH.read_text('utf-8')
        self.assertTrue(ast.parse(text,feature_version=(3,9)).body)


if __name__=='__main__':
    unittest.main()
