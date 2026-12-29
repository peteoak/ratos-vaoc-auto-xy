"""RC16 inline diagnostic G-code transformation acceptance.

Offline only. Assert that the ORIGINAL RatOS END_PRINT survives byte for byte,
including an optional trailing Orca M73; no legacy completion wrapper remains.
"""
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'/'tools'))
import rc16_postprint_inline_rc16 as inline
from test_rc16_postprint_terminal_lab import GCODE

class InlinePostprintTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.name='__AutoXY_RC16_'+'e'*24+'.gcode'
        self.path=self.root/self.name
        self.original=self.root/'customer.gcode'
        self.original.write_bytes(GCODE)

    def measure(self,tail=b''):
        content=GCODE+tail
        self.path.write_bytes(content)
        r=inline.seal_postprint_terminal(self.root,self.name,owner_armed=True)
        out=self.path.read_bytes()
        self.assertEqual(r['original_prepared_sha256'],hashlib.sha256(content).hexdigest())
        self.assertEqual(r['final_postprint_sha256'],hashlib.sha256(out).hexdigest())
        self.assertEqual(r['postprint_wrapper_command'],'AUTOXY_POSTPRINT_MEASURE')
        self.assertTrue(r['native_end_print_preserved_verbatim'])
        self.assertNotIn(b'AUTOXY_POSTPRINT_SUCCESS_END',out)
        self.assertEqual(out.count(b'END_PRINT\n'),1)
        marker=b'AUTOXY_POSTPRINT_MEASURE TOKEN='+r['postprint_terminal_nonce'].encode()
        self.assertEqual(out.count(marker),1)
        self.assertIn(marker+b'\nEND_PRINT\n',out)
        self.assertEqual(self.original.read_bytes(),GCODE)
        proof=inline.inspect_sealed_terminal(self.root,self.name,
            nonce=r['postprint_terminal_nonce'],
            expected_sha=r['final_postprint_sha256'])
        self.assertEqual(proof['status'],'POSTPRINT_VERIFIED_NOT_AUTHORIZED')
        return out

    def test_original_end_print_preserved_without_suffix(self):
        result=self.measure()
        self.assertTrue(result.endswith(b'END_PRINT\n; trailing comment\n'))

    def test_orca_m73_kept_after_original_end_print(self):
        result=self.measure(b'M73 P100\n')
        self.assertTrue(result.endswith(b'END_PRINT\n; trailing comment\nM73 P100\n'))
        self.assertLess(result.index(b'AUTOXY_POSTPRINT_MEASURE'),
                        result.index(b'END_PRINT\n'))
        self.assertLess(result.index(b'END_PRINT\n'),result.index(b'M73 P100'))

    def test_m73_crlf(self):
        self.path.write_bytes(GCODE.replace(b'\n',b'\r\n')+
                              b'M73 P100 R0\r\n')
        r=inline.seal_postprint_terminal(self.root,self.name,owner_armed=True)
        out=self.path.read_bytes()
        self.assertIn(b'AUTOXY_POSTPRINT_MEASURE TOKEN=',out)
        self.assertIn(b'\r\nEND_PRINT\r\n',out)
        self.assertTrue(out.endswith(b'M73 P100 R0\r\n'))
        self.assertTrue(inline.inspect_sealed_terminal(self.root,self.name,
            nonce=r['postprint_terminal_nonce'],
            expected_sha=r['final_postprint_sha256']))

    def test_operator_must_arm(self):
        self.path.write_bytes(GCODE)
        before=self.path.read_bytes()
        with self.assertRaises(inline.Refuse):
            inline.seal_postprint_terminal(self.root,self.name,owner_armed=False)
        self.assertEqual(self.path.read_bytes(),before)

    def test_reject_unsafe_tail_without_writing(self):
        for tail in [b'M84\n',b'G1 X4\n',b'M104 S0\n',
                     b'CANCEL_PRINT\n',b'END_PRINT\n',b'M73 P100\nG1 X4\n',
                     b'M73 P100\nM73 P100\n',b'M73 P101\n']:
            with self.subTest(tail=tail):
                self.path.write_bytes(GCODE+tail)
                before=self.path.read_bytes()
                with self.assertRaises(inline.Refuse):
                    inline.seal_postprint_terminal(self.root,self.name,owner_armed=True)
                self.assertEqual(self.path.read_bytes(),before)

    def test_modified_nonce_or_file_after_prepare_rejected(self):
        content=self.measure(b'M73 P100\n')
        self.path.write_bytes(content.replace(
            b'AUTOXY_POSTPRINT_MEASURE TOKEN=',
            b'AUTOXY_POSTPRINT_MEASURE TOKEN=0',1))
        with self.assertRaises(inline.Refuse):
            inline.inspect_sealed_terminal(self.root,self.name,
                nonce='1'*64,expected_sha=hashlib.sha256(content).hexdigest())

    def test_no_duplicate_reuse(self):
        self.measure()
        source=self.path.read_bytes()
        with self.assertRaises(inline.Refuse):
            inline.seal_postprint_terminal(self.root,self.name,owner_armed=True)
        self.assertEqual(self.path.read_bytes(),source)

if __name__=='__main__':
    unittest.main()
