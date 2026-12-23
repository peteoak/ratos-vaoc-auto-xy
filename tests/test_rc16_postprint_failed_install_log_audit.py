"""Offline privacy and safety tests for postprint install failure log classifier."""
import ast
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
SPEC=importlib.util.spec_from_file_location(
    'rc16_fail_log',
    ROOT/'scripts/rc16_postprint_failed_install_log_audit.py')
module=importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)


class FailedInstallLogAuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.log_dir=self.root/'logs'
        self.log_dir.mkdir()

    def test_python39_parses(self):
        self.assertTrue(ast.parse(SPEC.origin and Path(SPEC.origin).read_text(),
                                  feature_version=(3,9)).body)

    def test_only_categories_and_no_private_errors_leaked(self):
        original=(
            "2026-12-22 22:37:42 Config error\n"
            "Unable to load module auto_xy_postprint_rc16\n"
            "File /home/pi/printer_data/config/printer.cfg secret_password=OPENAI_FAKE_SECRET\n"
            "Traceback (most recent call last):\n"
            "  File /home/pi/auto_xy/klipper/auto_xy_postprint_rc16.py\n"
            "AttributeError: 'Foo' object has no attribute 'bar' at https://camera.private/?token=OPENAI_FAKE_SECRET\n")
        result=module._analyze(original.encode())
        self.assertGreater(result['category_count'].get('postprint_addon_name_present',0),0)
        self.assertGreater(result['category_count'].get('python_exception',0),0)
        output=json.dumps(result)
        self.assertNotIn('OPENAI_FAKE_SECRET',output)
        self.assertNotIn('printer.cfg',output)
        self.assertNotIn('camera.private',output)
        self.assertIn('auto_xy_postprint_rc16',output)

    def test_log_read_never_follows_symlinks(self):
        external=self.root/'private'
        external.write_text('sensitive')
        link=self.log_dir/'klippy.log'
        link.symlink_to(external)
        data,error=module._safe_log(link)
        self.assertIsNone(data)
        self.assertIn(error,('LINKED_PATH','UNSAFE_FILE_TYPE'))

    def test_real_local_log_file_is_not_modified(self):
        path=self.log_dir/'klippy.log'
        value=b"Python RuntimeError: postprint module error\n"
        path.write_bytes(value)
        before=path.stat()
        raw,err=module._safe_log(path)
        self.assertIsNone(err)
        self.assertEqual(raw,value)
        self.assertEqual(path.read_bytes(),value)
        self.assertEqual(path.stat().st_mtime_ns,before.st_mtime_ns)

    def test_journal_command_is_readonly_and_output_never_emitted(self):
        commands=[]
        def fake(argv,**kw):
            commands.append(argv)
            self.assertNotIn('restart',argv)
            self.assertNotIn('sudo',argv)
            self.assertEqual(kw['stdin'],subprocess.DEVNULL)
            self.assertEqual(kw['stderr'],subprocess.DEVNULL)
            return subprocess.CompletedProcess(
                args=argv,returncode=0,
                stdout=b"Config error: module not found APIKEY=PRIVATE")
        with patch.object(module.shutil,'which',return_value='/usr/bin/journalctl'),\
             patch.object(module.subprocess,'run',side_effect=fake):
            outcome=module._journal('2026-12-22 22:30:00',
                                    '2026-12-22 22:55:00')
        self.assertEqual(outcome['status'],'READ_ONLY')
        self.assertNotIn('PRIVATE',json.dumps(outcome))
        self.assertEqual(len(commands),1)
        self.assertIn('--unit=klipper.service',commands[0])

    def test_pi_local_timezone_not_interpreted_as_current_timezone(self):
        with patch.object(module.shutil,'which',return_value=None),\
             patch.object(module,'LOG_ROOT',self.log_dir):
            result=module.audit()
        self.assertEqual(result['journal']['status'],'JOURNALCTL_NOT_FOUND')
        self.assertEqual(result['journal_window_in_pi_local_time']['since'],
                         '2026-12-22 22:30:00')
        self.assertTrue(result['no_printer_files_modified'])
        self.assertTrue(result['postprint_beta_installer_still_suspended'])

    def test_no_journal_error_does_not_invent_root_cause(self):
        with patch.object(module.shutil,'which',return_value=None),\
             patch.object(module,'LOG_ROOT',self.log_dir):
            result=module.audit()
        self.assertFalse(result['historical_install_failure_cause_proven'])

    def test_only_bounded_logs_and_no_content(self):
        path=self.log_dir/'klippy.log'
        path.write_text('Random customer API token OPENAI_FAKE_SECRET')
        with patch.object(module.shutil,'which',return_value=None),\
             patch.object(module,'LOG_ROOT',self.log_dir):
            result=module.audit()
        self.assertEqual(len(result['log_files']),1)
        self.assertNotIn('OPENAI_FAKE_SECRET',json.dumps(result))
        self.assertEqual(result['log_files'][0]['read_status'],'READ_ONLY')


if __name__=='__main__':
    unittest.main()
