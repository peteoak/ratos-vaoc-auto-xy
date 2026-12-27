"""Exact v2.1 exit-one read-only site diagnostic synthetic acceptance."""
import ast
from pathlib import Path
import importlib.util
import json
import tempfile
import unittest
from unittest.mock import patch
from subprocess import CompletedProcess

ROOT=Path(__file__).resolve().parents[1]
SCRIPT=ROOT/'scripts/rc16_postprint_v21_exit1_readonly.py'
spec=importlib.util.spec_from_file_location('rc16_v21_exit1',SCRIPT)
d=importlib.util.module_from_spec(spec)
spec.loader.exec_module(d)

PHASES=(
    'READ_ONLY_PREFLIGHT_PASS','BACKUP_COMPLETE',
    'SOURCE_INSTALL_IN_PROGRESS','SOURCES_INSTALLED',
    'SERVICE_START_REQUESTED','INSTALL_FAILED',
    'RESTORE_ORIGINAL_SOURCES_IN_PROGRESS',
    'ORIGINAL_SOURCES_RESTORED',
    'ORIGINAL_SERVICE_RESTART_REQUESTED','ORIGINAL_RUNTIME_NOT_VERIFIED',
)


class V21ReadOnlyTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name)
        self.dir=root/'20261227T065737-05d67a552ad09c29'
        self.dir.mkdir()
        self.receipt=self.dir/'phase_receipt.json'
        self.receipt.write_text(json.dumps({'phases':[
            {'phase':n,'source_state':'ORIGINAL_HASHES_VERIFIED'
             if n=='ORIGINAL_SOURCES_RESTORED' else 'UNVERIFIED'}
            for n in PHASES
        ]}))
        old=d.BACKUP_ROOT
        d.BACKUP_ROOT=root
        self.addCleanup(setattr,d,'BACKUP_ROOT',old)

    def test_python39_grammar(self):
        self.assertTrue(ast.parse(SCRIPT.read_text(),
                                  feature_version=(3,9)).body)

    def test_owner_actual_receipt_time_is_precise_different_window(self):
        result=d.receipt_window(self.receipt)
        self.assertEqual(
            result['window_in_pi_local_clock'],
            {'since':'2026-12-27 06:42:37',
             'until':'2026-12-27 07:12:37'})
        self.assertTrue(result['original_sources_verified'])
        self.assertTrue(result['both_attempts_finished_before_runtime_checks'])

    def test_refuse_symlink_and_hardlink_private_receipts(self):
        other=self.dir/'saved.json'
        other.write_text(self.receipt.read_text())
        self.receipt.unlink()
        self.receipt.symlink_to(other)
        with self.assertRaises(ValueError):
            d.receipt_window(self.receipt)
        self.receipt.unlink()
        import os
        os.link(other,self.receipt)
        with self.assertRaisesRegex(ValueError,
                                    'UNTRUSTED_PRIVATE_RECEIPT'):
            d.receipt_window(self.receipt)

    def test_wrong_receipt_phase_cannot_claim_restoration(self):
        raw=json.loads(self.receipt.read_text())
        raw['phases']=[row for row in raw['phases']
                       if row['phase']!='ORIGINAL_SOURCES_RESTORED']
        self.receipt.write_text(json.dumps(raw))
        with self.assertRaisesRegex(ValueError,
                                    'WRONG_INCIDENT_OR_PHASE_ORDER'):
            d.receipt_window(self.receipt)

    def test_only_readonly_systemctl_and_sudo_policy_commands_are_called(self):
        observed=[]
        def fake_run(cmd,**kwargs):
            observed.append(cmd)
            if cmd[1]=='show':
                stdout=(b'ActiveState=active\nSubState=running\n'
                        b'Result=success\nRefuseManualStop=yes\n'
                        b'CanStart=yes\nCanStop=no\n')
            elif 'journalctl' in cmd[0]:
                stdout=b'{"MESSAGE":"Error: restart failed, PRIVATE_PASS=secret"}\n'
            else:
                stdout=b''
            return CompletedProcess(cmd,0,stdout,b'')
        with patch.object(d.shutil,'which',
                          side_effect=lambda name:'/usr/bin/'+name),\
             patch.object(d.subprocess,'run',side_effect=fake_run):
            report=d.audit(str(self.receipt))
        self.assertTrue(report['no_service_restart_sent'])
        self.assertTrue(report['no_gcode_or_motion_sent'])
        self.assertEqual(report['systemd']['current_properties']
                         ['RefuseManualStop'],'yes')
        self.assertFalse(report['sudo']
                         ['policy_proves_restart_operational'])
        self.assertTrue(all('restart' not in cmd or '-l' in cmd
                            for cmd in observed))
        self.assertEqual(len(observed),4)
        self.assertNotIn('PRIVATE_PASS',json.dumps(report))
        self.assertIn('failed_to_start_or_stop',
                      report['klipper_unit_journal']['category_counts_only'])

    def test_sudo_listing_zero_exit_does_not_prove_nopasswd(self):
        outputs=[
            (b'(root) /usr/bin/systemctl restart klipper',False),
            (b'(root) NOPASSWD: /usr/bin/systemctl restart klipper',True),
        ]
        for text,flag in outputs:
            with self.subTest(flag=flag):
                res=CompletedProcess(['sudo','-n','-l'],0,text,b'')
                with patch.object(d.shutil,'which',
                                  side_effect=lambda n:'/usr/bin/'+n),\
                     patch.object(d.subprocess,'run',return_value=res):
                    x=d.sudo_policy()
                self.assertEqual(x['exact_command_policy_return_code'],0)
                self.assertEqual(x['listing_mentions_nopasswd'],flag)
                self.assertFalse(x['policy_proves_restart_operational'])
                self.assertFalse(x['policy_proves_passwordless_restart'])

    def test_zero_visible_journal_entries_not_celebrated_as_no_error(self):
        result=CompletedProcess(['journalctl'],0,b'',b'')
        with patch.object(d.shutil,'which',
                          return_value='/usr/bin/journalctl'),\
             patch.object(d.subprocess,'run',return_value=result):
            report=d.journal_summary({'since':'2026-12-27 06:42:37',
                                       'until':'2026-12-27 07:12:37'},
                                      'klipper')
        self.assertEqual(report['status'],'NO_VISIBLE_ENTRIES')
        self.assertTrue(report[
            'zero_entries_does_not_prove_no_service_errors'])

    def test_service_show_output_drops_unknown_and_unsafe_properties(self):
        stdout=(b'ActiveState=active\nSubState=running\n'
                b'FragmentPath=/home/pi/private/secret.cfg\n'
                b'InvocationID=secret\nResult=success\n'
                b'RefuseManualStop=no\n')
        with patch.object(d.shutil,'which',return_value='/bin/systemctl'),\
             patch.object(d.subprocess,'run',
                          return_value=CompletedProcess(['x'],0,stdout,b'')):
            report=d.systemd_unit()
        self.assertNotIn('FragmentPath',report['current_properties'])
        self.assertNotIn('InvocationID',report['current_properties'])
        self.assertEqual(report['current_properties']['Result'],'success')

    def test_error_text_with_private_credentials_never_exposed(self):
        from subprocess import CompletedProcess
        result=CompletedProcess(['x'],1,b'',b'permission denied token=SECRET')
        with patch.object(d.shutil,'which',return_value='/usr/bin/journalctl'),\
             patch.object(d.subprocess,'run',return_value=result):
            r=d.journal_summary({'since':'2026-12-27 06:42:37',
                                 'until':'2026-12-27 07:12:37'},'sudo')
        self.assertNotIn('SECRET',json.dumps(r))
        self.assertTrue(r['permission_error_indicated'])

if __name__=='__main__':
    unittest.main()
