"""AutoXY RC16 inline terminal position: real 67k comments-only footer.

The original Klipper virtual-SD EOF-distance guard refused an owner print
with a 102,899-byte protected file and 67,377 bytes after its signed command.
This test invokes the actual new source _selected_live against an
independently structured temporary file. No physical printer/device access.
"""
import ast
from pathlib import Path
import tempfile
from types import SimpleNamespace
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
import auto_xy_postprint_inline_footer_rc16 as runtime

NAME='__AutoXY_RC16_'+'a'*24+'.gcode'
NONCE='b'*64
SIGNED=('AUTOXY_POSTPRINT_MEASURE TOKEN='+NONCE).encode()

class FooterAwareTerminal(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/NAME
        self.footer=(b'; generated printer settings metadata\n' * 1800)
        self.before=(b'G1 X10 Y10 F3000\n' * 2000)
        self.content=self.before+SIGNED+b'\nEND_PRINT\n'+self.footer+b'M73 P100\n'
        self.path.write_bytes(self.content)
        self.marker=self.content.index(SIGNED)
        self.sd={
            'is_active':True,
            'file_path':str(self.path),
            'file_size':len(self.content),
            'file_position':self.marker+len(SIGNED)+1,
        }
        self.obj=runtime.AutoXYPostprintRC16.__new__(runtime.AutoXYPostprintRC16)
        self.obj.reactor=SimpleNamespace(monotonic=lambda:5.)
        self.obj.printer=SimpleNamespace(
            lookup_object=lambda name:
            SimpleNamespace(get_status=lambda now:self.sd))
        self.obj.gate=SimpleNamespace(
            sts=lambda name:{'state':'printing','filename':NAME},
            _protected_session={'phase':'FINISHING','filename':NAME,'invalid':False},
            flag=lambda name:False)
        st=self.path.stat()
        self.obj._prepared={
            'filename':NAME,
            'nonce':NONCE,
            'fingerprint':[st.st_dev,st.st_ino,st.st_size,
                           st.st_mtime_ns,st.st_ctime_ns],
            'sha':'a'*64,
        }

    def test_valid_command_with_huge_comment_footer_is_allowed(self):
        self.assertGreater(len(self.content)-self.marker,67000)
        self.assertGreater(self.sd['file_size']-self.sd['file_position'],2048)
        self.assertIs(self.obj._selected_live(),self.sd)
        self.assertEqual(self.obj._prepared['inline_terminal_start'],self.marker)

    def test_position_earlier_than_signed_command_still_refuses(self):
        self.sd['file_position']=self.marker-2049
        with self.assertRaisesRegex(runtime.PostprintRefusal,
                                    'Not yet at the signed protected inline'):
            self.obj._selected_live()

    def test_small_position_reporting_lag_bounded(self):
        self.sd['file_position']=self.marker-2048
        self.assertIs(self.obj._selected_live(),self.sd)

    def test_klipper_can_read_ahead_comments_to_end_of_file(self):
        self.sd['file_position']=len(self.content)
        self.assertIs(self.obj._selected_live(),self.sd)

    def test_wrong_file_name_and_protected_start_gate_refuse(self):
        self.obj.gate._protected_session['phase']='STARTING'
        with self.assertRaisesRegex(runtime.PostprintRefusal,
                                    'Original six-gate print-start'):
            self.obj._selected_live()
        self.obj.gate._protected_session['phase']='FINISHING'
        self.sd['is_active']=False
        with self.assertRaisesRegex(runtime.PostprintRefusal,
                                    'Selected verified virtual-SD'):
            self.obj._selected_live()

    def test_m73_progress_retained_after_native_end(self):
        self.assertEqual(runtime.AutoXYPostprintRC16._inspect_original_terminal(
            self.path,NONCE),self.marker)
        self.assertTrue(self.path.read_bytes().endswith(b'M73 P100\n'))

    def test_untrusted_tail_motion_or_duplicate_terminal_refused(self):
        for extra in (b'G1 X15\n',b'M84\n',SIGNED+b'\n',
                      b'END_PRINT\n',b'AUTOXY_PRINT_BEGIN\n',
                      b'M73 P100\nM73 P100\n'):
            with self.subTest(extra=extra):
                self.path.write_bytes(self.before+SIGNED+b'\nEND_PRINT\n'+extra)
                with self.assertRaises(runtime.PostprintRefusal):
                    runtime.AutoXYPostprintRC16._inspect_original_terminal(
                        self.path,NONCE)

    def test_wrong_token_or_wrong_order_refused(self):
        for data in (
            self.before+SIGNED+b'\nG1 X12\nEND_PRINT\n',
            self.before+b'AUTOXY_POSTPRINT_MEASURE TOKEN='+
                b'0'*64+b'\nEND_PRINT\n',
            self.before+b'END_PRINT\n'+SIGNED+b'\n',
        ):
            with self.subTest(kind=len(data)):
                self.path.write_bytes(data)
                with self.assertRaises(runtime.PostprintRefusal):
                    runtime.AutoXYPostprintRC16._inspect_original_terminal(
                        self.path,NONCE)

    def test_owner_source_changed_after_registration_refuses(self):
        self.path.write_bytes(self.content+b';tampered\n')
        with self.assertRaisesRegex(runtime.PostprintRefusal,
                                    'Protected G-code was modified'):
            self.obj._selected_live()

    def test_no_negative_or_overflow_file_position(self):
        for n in (-1,len(self.content)+1,None,'8'):
            self.sd['file_position']=n
            with self.subTest(position=n):
                with self.assertRaisesRegex(runtime.PostprintRefusal,
                                            'Invalid virtual SD execution position'):
                    self.obj._selected_live()

    def test_python39_valid_and_original_release_source_pinned(self):
        raw=(ROOT/'src/auto_xy_postprint_inline_footer_rc16.py').read_text()
        self.assertTrue(ast.parse(raw,feature_version=(3,9)).body)
        original=(ROOT/'src/auto_xy_postprint_inline_runtime_rc16.py').read_text()
        self.assertIn('0<=remaining<=2048',original)
        self.assertNotIn('0<=remaining<=2048',raw)

if __name__=='__main__':
    unittest.main()
