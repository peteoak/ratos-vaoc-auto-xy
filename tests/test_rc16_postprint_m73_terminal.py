"""Fail-closed Orca/RatOS terminal progress M73 compatibility.

Real generated source files in throwaway temporary directories; zero printer
configuration, G-code execution, camera or Klipper actions.
"""
import hashlib
import sys
from pathlib import Path
import tempfile
import unittest
import ast

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'/'tools'))
import rc16_postprint_terminal_m73_rc16 as terminal
import rc16_prepare_worker as worker
from test_rc16_postprint_terminal_lab import GCODE

class M73TerminalProgressAcceptance(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.name='__AutoXY_RC16_'+'d'*24+'.gcode'
        self.path=self.root/self.name

    def check(self,raw):
        self.path.write_bytes(raw)
        result=terminal.seal_postprint_terminal(
            self.root,self.name,owner_armed=True)
        sealed=self.path.read_bytes()
        self.assertEqual(result['original_prepared_sha256'],
                         hashlib.sha256(raw).hexdigest())
        self.assertEqual(result['final_postprint_sha256'],
                         hashlib.sha256(sealed).hexdigest())
        self.assertTrue(terminal.inspect_sealed_terminal(
            self.root,self.name,
            nonce=result['postprint_terminal_nonce'],
            expected_sha=result['final_postprint_sha256']))
        self.assertTrue(worker.verify(
            self.root,self.name,'independent',
            result['final_postprint_sha256'])['protected'])
        self.assertNotIn(b'\nEND_PRINT\n',sealed)
        self.assertEqual(sealed.count(b'AUTOXY_POSTPRINT_SUCCESS_END TOKEN='),1)
        self.assertLess(sealed.index(b'M73 '),
                        sealed.index(b'AUTOXY_POSTPRINT_SUCCESS_END TOKEN='))
        return sealed

    def test_one_orca_trailing_progress_m73_p100(self):
        original=GCODE+b'M73 P100\n'
        sealed=self.check(original)
        self.assertTrue(sealed.endswith(b'; trailing comment\n'))
        self.assertEqual(sealed.count(b'M73 P100'),1)

    def test_progress_m73_p100_r0_with_comment_and_crlf(self):
        original=GCODE.replace(b'\n',b'\r\n')+b'M73 P100 R0 ; done\r\n'
        sealed=self.check(original)
        self.assertIn(b'M73 P100 R0 ; done\r\n',sealed)
        self.assertEqual(sealed.count(b'M73 P100 R0'),1)

    def test_no_final_newline_progress_separated(self):
        sealed=self.check(GCODE+b'M73 P100')
        self.assertIn(b'M73 P100\nAUTOXY_POSTPRINT_SUCCESS_END',sealed)

    def test_ordinary_end_print_without_m73_unchanged_behavior(self):
        self.path.write_bytes(GCODE)
        out=terminal.seal_postprint_terminal(
            self.root,self.name,owner_armed=True)
        self.assertTrue(terminal.inspect_sealed_terminal(
            self.root,self.name,
            nonce=out['postprint_terminal_nonce'],
            expected_sha=out['final_postprint_sha256']))
        self.assertNotIn(b'M73 P100',self.path.read_bytes())

    def test_other_executable_commands_always_refused(self):
        for tail in (
            b'G1 X100\n',b'M84\n',b'SAVE_CONFIG\n',
            b'CANCEL_PRINT\n',b'SDCARD_RESET_FILE\n',
            b'RESTART\n',b'END_PRINT\n',b'M104 S0\n',
            b'M73 P101\n',b'M73 P-1\n',b'M73 P99 X1\n',
            b'M73 P100\nG1 X1\n',b'M73 P100\nM73 P100\n',
            b'M73 P100 R-1\n',b'M73 P100 R9999999\n',
            b'M73 ; missing P\n'):
            with self.subTest(tail=tail):
                original=GCODE+tail
                self.path.write_bytes(original)
                with self.assertRaises(terminal.Refuse):
                    terminal.seal_postprint_terminal(
                        self.root,self.name,owner_armed=True)
                self.assertEqual(self.path.read_bytes(),original)

    def test_bare_end_print_is_still_mandatory(self):
        original=GCODE.replace(b'END_PRINT\n',b'END_PRINT PARAM=1\n')+b'M73 P100\n'
        self.path.write_bytes(original)
        with self.assertRaises(terminal.Refuse):
            terminal.seal_postprint_terminal(self.root,self.name,owner_armed=True)
        self.assertEqual(self.path.read_bytes(),original)

    def test_original_user_file_and_offsets_never_modified(self):
        original=self.root/'user_print.gcode'
        original.write_bytes(GCODE+b'M73 P100\n')
        before=original.read_bytes()
        self.check(GCODE+b'M73 P100\n')
        self.assertEqual(original.read_bytes(),before)

    def test_module_is_valid_py39_and_no_duplicate_functions(self):
        text=(ROOT/'src/tools/rc16_postprint_terminal_m73_rc16.py').read_text()
        self.assertEqual(text.count('def _inventory('),1)
        self.assertEqual(text.count('def _rewrite('),1)
        self.assertTrue(ast.parse(text,feature_version=(3,9)).body)

if __name__=='__main__':
    unittest.main()
