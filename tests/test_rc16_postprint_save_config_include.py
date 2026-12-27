"""Exact Klipper SAVE_CONFIG preservation during postprint include insertion.

Source-only tests; all file installation/recovery happens in throwaway
temporary directories with real reviewed RC16 payload hashes. Never sends
G-code, touches the owner's printer or edits persisted offsets.
"""
import ast
import os
from pathlib import Path
import stat
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tests'))
import test_rc16_postprint_file_adapter_transaction as fixture

fs=fixture.fs

MARKER=b'#*# <---------------------- SAVE_CONFIG ---------------------->'
BASE=(b'# printer owner configuration\n'
      b'[heater_bed]\n'
      b'sensor_type: Generic 3950\n'
      b'heater_pin: PB3\n')
AUTOSAVE=(MARKER+b'\n'
          b'#*# [heater_bed]\n'
          b'#*# control = pid\n'
          b'#*# pid_Kp = 56.123\n'
          b'#*# pid_Ki = 2.456\n'
          b'#*# pid_Kd = 327.321\n'
          b'#*# [probe]\n'
          b'#*# z_offset = -0.0225\n')
ORIGINAL=BASE+AUTOSAVE


class AutosaveIncludeTests(unittest.TestCase):
    def test_python39(self):
        self.assertTrue(ast.parse(
            (ROOT/'src/auto_xy_postprint_file_adapter_rc16.py').read_text(),
            feature_version=(3,9)).body)

    def test_preserve_whole_autosave_pid_and_offsets_verbatim(self):
        patched=fs.with_postprint_include(ORIGINAL)
        self.assertIn(fs.INCLUDE,patched)
        self.assertEqual(patched.count(MARKER),1)
        self.assertLess(patched.index(b'[include auto_xy_postprint_rc16.cfg]'),
                        patched.index(MARKER))
        self.assertEqual(patched[patched.index(MARKER):],AUTOSAVE)
        self.assertIn(b'#*# control = pid\n',patched)
        self.assertEqual(ORIGINAL,patched.replace(fs.INCLUDE,b'',1))

    def test_well_formed_crlf_autosave_is_preserved(self):
        original=ORIGINAL.replace(b'\n',b'\r\n')
        patched=fs.with_postprint_include(original)
        self.assertEqual(patched[patched.index(MARKER):],
                         AUTOSAVE.replace(b'\n',b'\r\n'))

    def test_config_without_save_config_retains_old_append_behaviour(self):
        original=BASE
        self.assertEqual(fs.with_postprint_include(original),original+fs.INCLUDE)

    def test_refuse_more_than_one_save_config_header(self):
        with self.assertRaisesRegex(fs.Refused,'MULTIPLE_SAVE_CONFIG'):
            fs.with_postprint_include(ORIGINAL+AUTOSAVE)

    def test_refuse_unexpected_non_comment_trailer_after_autosave(self):
        with self.assertRaisesRegex(fs.Refused,'UNRECOGNISED_SAVE_CONFIG'):
            fs.with_postprint_include(
                ORIGINAL+b'[include malicious_after_save.cfg]\n')

    def test_refuse_existing_postprint_include(self):
        with self.assertRaisesRegex(fs.Refused,'CONFIG_ALREADY_INCLUDES'):
            fs.with_postprint_include(
                BASE+fs.INCLUDE+AUTOSAVE)

    def test_save_config_empty_or_with_trailing_blank_lines(self):
        self.assertEqual(
            fs.with_postprint_include(BASE+MARKER+b'\n')[-
                (len(MARKER)+1):],
            MARKER+b'\n')
        data=ORIGINAL+b'\n\n'
        self.assertEqual(fs.with_postprint_include(data)[
            fs.with_postprint_include(data).index(MARKER):],
            AUTOSAVE+b'\n\n')


class AutosaveExactTransaction(unittest.TestCase):
    def setUp(self):
        self.fi=fixture.ActualFileAdapterTests('test_python39_source')
        self.fi.setUp()
        self.addCleanup(self.fi.doCleanups)
        self.fi.original_cfg=ORIGINAL
        self.fi.cfg.write_bytes(ORIGINAL)
        os.chmod(self.fi.cfg,0o640)

    def test_real_source_install_and_original_restore_preserve_pid(self):
        agent=self.fi.adapter
        agent.preflight()
        agent.backup_originals()
        agent.apply_new_sources()
        self.assertEqual(self.fi.cfg.read_bytes(),fs.with_postprint_include(ORIGINAL))
        self.assertEqual(
            stat.S_IMODE(self.fi.cfg.stat().st_mode),0o640)
        self.assertTrue(agent.link().is_symlink())
        agent.restore_sources()
        self.assertEqual(self.fi.cfg.read_bytes(),ORIGINAL)
        self.assertFalse(agent.link().is_symlink())
        self.assertEqual(
            self.fi.owner_secret.read_bytes(),
            b'PRIVATE XY OFFSETS DO NOT TOUCH')

    def test_new_process_private_receipt_recovery_uses_new_config_digest(self):
        agent=self.fi.adapter
        agent.preflight()
        agent.backup_originals()
        agent.apply_new_sources()
        agent.durable_receipt('SOURCE_INSTALL_IN_PROGRESS',{
            'phase':'SOURCE_INSTALL_IN_PROGRESS',
            'source_state':'MAY_BE_PARTIAL',
            'runtime_state':'UNVERIFIED',
            'reason_code':'',
            'printer_print_authorized':False,
            'postprint_motion_authorized':False,
        })
        fresh=fs.SourceTransaction(
            self.fi.roots,agent.payload,agent.hashes)
        result=fresh.resume_private_backup(
            agent.backup/'phase_receipt.json')
        self.assertEqual(result['status'],
                         'PRIVATE_ORIGINALS_VERIFIED_FOR_RECOVERY')
        fresh.restore_sources()
        self.assertEqual(self.fi.cfg.read_bytes(),ORIGINAL)
        fresh.verify_original_sources()


if __name__=='__main__':
    unittest.main()
