"""RC16 v2 historical restart-stage read-only classifier tests.

The expected historical stage sequence is copied from the owner's Dec 27
private receipt by phase names ONLY, never from their private printer files.
All subprocess executions and journal text are simulated in disposable tests.
"""
import ast
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
SCRIPT=ROOT/'scripts/rc16_postprint_v2_restart_stage_readonly.py'
spec=importlib.util.spec_from_file_location('v2_restart_history',SCRIPT)
audit=importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)

PHASES=(
    'READ_ONLY_PREFLIGHT_PASS','BACKUP_COMPLETE',
    'SOURCE_INSTALL_IN_PROGRESS','SOURCES_INSTALLED',
    'SERVICE_START_REQUESTED','INSTALL_FAILED',
    'RESTORE_ORIGINAL_SOURCES_IN_PROGRESS',
    'ORIGINAL_SOURCES_RESTORED','ORIGINAL_SERVICE_RESTART_REQUESTED',
    'ORIGINAL_RUNTIME_NOT_VERIFIED',
)


class RestartStageSafetyAcceptance(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name)
        self.folder=root/'20261227T060007-f11569b2915c88d6'
        self.folder.mkdir()
        self.receipt=self.folder/'phase_receipt.json'
        self.oldroot=audit.ROOT
        audit.ROOT=root
        self.addCleanup(setattr,audit,'ROOT',self.oldroot)
        self.receipt.write_text(json.dumps({'phases':[
            {'phase':name,
             'source_state':'ORIGINAL_HASHES_VERIFIED'
                if name=='ORIGINAL_SOURCES_RESTORED'
                else 'UNVERIFIED',
             'reason_code':'InstallerRefused'} for name in PHASES
        ]}))

    def test_py39(self):
        self.assertTrue(ast.parse(SCRIPT.read_text(),feature_version=(3,9)).body)

    def test_exact_phase_boundaries_identify_two_restart_command_failures(self):
        r=audit._read_private_receipt(self.receipt)
        self.assertTrue(r['captured_restart_command_failed_both_attempts'])
        self.assertTrue(r['new_sources_verified_before_first_restart'])
        self.assertTrue(r['original_sources_sha256_restored_in_receipt'])
        self.assertFalse(r['new_runtime_verification_was_reached'])
        self.assertFalse(r['original_runtime_check_was_reached'])
        self.assertFalse(r['historical_error_subtype_logged'])

    def test_unrelated_recovery_phase_sequence_does_not_invent_failed_restart(self):
        raw=json.loads(self.receipt.read_text())
        raw['phases'].insert(5,{'phase':'ORIGINAL_RUNTIME_CHECK_REQUESTED'})
        self.receipt.write_text(json.dumps(raw))
        self.assertFalse(audit._read_private_receipt(
            self.receipt)['captured_restart_command_failed_both_attempts'])

    def test_readonly_commands_never_execute_restart_or_gcode(self):
        observed=[]
        def fake_which(cmd):
            return '/usr/bin/'+cmd
        def fake_run(cmd,*args,**kwargs):
            observed.append(cmd)
            if 'journalctl' in cmd[0]:
                stdout=b'{"MESSAGE":"Klipper service failed to start"}\n'
            elif 'show' in cmd:
                stdout=b'ActiveState=active\nSubState=running\nResult=success\n'
            else:
                stdout=b''
            from subprocess import CompletedProcess
            return CompletedProcess(cmd,0,stdout,b'')
        with patch.object(audit.shutil,'which',side_effect=fake_which),\
             patch.object(audit.subprocess,'run',side_effect=fake_run):
            r=audit.audit(str(self.receipt))
        self.assertTrue(r['no_restart_executed'])
        self.assertTrue(r['no_printer_actions_sent'])
        self.assertEqual(r['service_now']['exact_restart_policy_query_return_code'],0)
        self.assertGreaterEqual(r['history']['event_category_counts'].get(
            'unit_failed',0),1)
        self.assertTrue(all('restart' not in cmd[1:]
                            or '-l' in cmd for cmd in observed))
        self.assertFalse(any('POST' in str(cmd) for cmd in observed))

    def test_private_journal_text_never_surfaces_in_user_summary(self):
        s=b'{"MESSAGE":"Failed, password=PRIVATE123 path=/home/pi/config"}\n'
        from subprocess import CompletedProcess
        with patch.object(audit.shutil,'which',return_value='/usr/bin/journalctl'),\
             patch.object(audit.subprocess,'run',return_value=CompletedProcess(
                 ['journalctl'],0,s,b'')):
            out=audit._historical_unit_events()
        report=json.dumps(out)
        self.assertNotIn('PRIVATE123',report)
        self.assertNotIn('/home/pi/config',report)
        self.assertIn('unit_failed',report)

    def test_symlinked_private_receipt_rejected(self):
        reference=self.folder/'real.json'
        reference.write_text(self.receipt.read_text())
        self.receipt.unlink()
        self.receipt.symlink_to(reference)
        with self.assertRaises(ValueError):
            audit._read_private_receipt(self.receipt)

    def test_other_date_backup_path_not_accepted(self):
        self.folder.rename(self.folder.parent/'20261222T223740-another')
        with self.assertRaises(ValueError):
            audit._read_private_receipt(
                self.folder.parent/'20261222T223740-another'/'phase_receipt.json')

    def test_main_fail_closed_no_raw_exception_or_history(self):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            code=audit.main(['--receipt','/tmp/not_private.json'])
        self.assertEqual(code,2)
        data=json.loads(output.getvalue())
        self.assertTrue(data['no_restart_executed'])
        self.assertTrue(data['no_printer_actions_sent'])
        self.assertNotIn('/tmp/not_private.json',output.getvalue())


if __name__=='__main__':
    unittest.main()
