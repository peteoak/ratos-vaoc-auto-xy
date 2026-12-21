"""Offline post-print protected file final command + cancel-origin tests."""
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'/'tools'))
sys.path.insert(0,str(ROOT/'src'))
import rc16_postprint_terminal_lab as terminal
import rc16_prepare_worker as worker
from auto_xy_postprint_end_origin_rc16_lab import (
    PostPrintEndOrigin, EndOriginRefused,
)

HEADER=b'; processed by RatOS.PostProcessor 1.0.0 example idex\n'
GATES=(b'AUTOXY_PRINT_BEGIN BED_TEMP=90\n',
       b'AUTOXY_PRINT_PREPARE X=1\n',
       b'AUTOXY_PRINT_CALIBRATE\n',
       b'AUTOXY_PRINT_HOLD\n',
       b'AUTOXY_PRINT_CHECK\n',
       b'AUTOXY_PRINT_FINISH X=1\n')
GCODE=(HEADER+b'; ratos_meta begin test\n'+terminal.MARKER+b'\n'+
       b''.join(GATES)+b'; ratos_meta end test\n'
       +b'G1 X10 Y5 F5000\nG1 E4.0\nEND_PRINT\n; trailing comment\n')
SHA='a'*64

class PostPrintTerminalSealing(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.name='__AutoXY_RC16_'+'0123456789abcdef01234567'+'.gcode'
        self.path=self.root/self.name
        self.path.write_bytes(GCODE)

    def seal(self):
        return terminal.seal_postprint_terminal(
            self.root,self.name,owner_armed=True)

    def test_atomic_replace_only_generated_stage_and_original_file_preserved(self):
        original=self.root/'user_original.gcode'
        original.write_bytes(GCODE)
        before=original.read_bytes()
        r=self.seal()
        self.assertEqual(r['status'],'SEALED_NOT_AUTHORIZED')
        self.assertEqual(r['original_prepared_sha256'],hashlib.sha256(GCODE).hexdigest())
        self.assertEqual(r['final_postprint_sha256'],
                         hashlib.sha256(self.path.read_bytes()).hexdigest())
        self.assertEqual(original.read_bytes(),before)
        self.assertTrue(r['native_end_print_must_be_called'])
        self.assertFalse(r['print_or_motion_authorized'])
        self.assertFalse(r['offsets_or_commissioning_changed'])
        self.assertNotIn(b'\nEND_PRINT\n',self.path.read_bytes())
        self.assertIn(b'AUTOXY_POSTPRINT_SUCCESS_END TOKEN=',self.path.read_bytes())
        self.assertEqual(self.path.read_bytes().count(b'AUTOXY_POSTPRINT_SUCCESS_END'),1)
        self.assertTrue(terminal.inspect_sealed_terminal(
            self.root,self.name,nonce=r['postprint_terminal_nonce'],
            expected_sha=r['final_postprint_sha256']))

    def test_production_rc16_worker_still_recognises_protected_start(self):
        sealed=self.seal()
        prior=worker.verify(
            self.root,self.name,'independent',
            sealed['final_postprint_sha256'])
        self.assertTrue(prior['protected'])
        self.assertEqual(prior['stage_name'],self.name)
        self.assertEqual(prior['sha256'],sealed['final_postprint_sha256'])
        self.assertEqual(prior['fingerprint'],sealed['verified_fingerprint'])

    def test_owner_optin_absent_refuses_without_any_change(self):
        before=self.path.read_bytes()
        with self.assertRaisesRegex(terminal.Refuse,'owner one-use opt-in'):
            terminal.seal_postprint_terminal(self.root,self.name,owner_armed=False)
        self.assertEqual(before,self.path.read_bytes())

    def test_cannot_apply_postprint_token_twice(self):
        self.seal()
        with self.assertRaises(terminal.Refuse):
            self.seal()

    def test_extra_end_print_and_late_motion_refuse_without_changes(self):
        for change in (
            GCODE.replace(b'G1 E4.0\n',b'END_PRINT\nG1 E4.0\n'),
            GCODE.replace(b'; trailing comment',b'G1 X200'),
            GCODE.replace(b'END_PRINT\n',b'END_PRINT ARGS=1\n'),
            GCODE.replace(b'END_PRINT\n',b'CANCEL_PRINT\nEND_PRINT\n'),
            GCODE.replace(b'END_PRINT\n',b'AUTOXY_POSTPRINT_HOOK\nEND_PRINT\n')):
            self.path.write_bytes(change)
            with self.assertRaises(terminal.Refuse):
                self.seal()
            self.assertEqual(self.path.read_bytes(),change)

    def test_gate_sequence_absent_duplicate_or_out_of_order_refuse(self):
        for change in (
            GCODE.replace(b'AUTOXY_PRINT_HOLD\n',b''),
            GCODE.replace(b'AUTOXY_PRINT_HOLD\n',
                          b'AUTOXY_PRINT_HOLD\nAUTOXY_PRINT_HOLD\n'),
            GCODE.replace(GATES[0]+GATES[1],GATES[1]+GATES[0]),
            GCODE.replace(terminal.MARKER+b'\n',b'')):
            self.path.write_bytes(change)
            with self.assertRaisesRegex(terminal.Refuse,'six ordered'):
                self.seal()

    def test_reject_unprotected_or_unprocessed_file(self):
        text=GCODE.replace(HEADER,b'ordinary G-code header\n')
        self.path.write_bytes(text)
        with self.assertRaisesRegex(terminal.Refuse,'RatOS-processed'):
            self.seal()
        self.assertEqual(text,self.path.read_bytes())

    def test_source_symlink_and_original_gcode_rejected(self):
        (self.root/'user_original.gcode').write_bytes(GCODE)
        with self.assertRaises(terminal.Refuse):
            terminal.seal_postprint_terminal(
                self.root,'user_original.gcode',owner_armed=True)
        link=self.root/('__AutoXY_RC16_'+'e'*24+'.gcode')
        link.symlink_to(self.path)
        with self.assertRaisesRegex(terminal.Refuse,'Symlinked'):
            terminal.seal_postprint_terminal(
                self.root,link.name,owner_armed=True)

    def test_tampered_sealed_file_detected(self):
        r=self.seal()
        self.path.write_bytes(self.path.read_bytes()+b'G1 X245\n')
        with self.assertRaises(terminal.Refuse):
            terminal.inspect_sealed_terminal(
                self.root,self.name,nonce=r['postprint_terminal_nonce'],
                expected_sha=r['final_postprint_sha256'])

    def test_wrong_nonce_or_output_hash_detected(self):
        r=self.seal()
        with self.assertRaises(terminal.Refuse):
            terminal.inspect_sealed_terminal(
                self.root,self.name,nonce='b'*64,
                expected_sha=r['final_postprint_sha256'])
        with self.assertRaises(terminal.Refuse):
            terminal.inspect_sealed_terminal(
                self.root,self.name,nonce=r['postprint_terminal_nonce'],
                expected_sha='0'*64)

    def test_random_nonce_and_no_private_disk_receipt(self):
        first=self.seal()
        self.path.write_bytes(GCODE)
        second=self.seal()
        self.assertNotEqual(first['postprint_terminal_nonce'],
                            second['postprint_terminal_nonce'])
        self.assertEqual(sorted(x.name for x in self.root.iterdir()),
                         [self.name])

    def test_crlf_accepted_and_terminal_ends_without_newline(self):
        original=GCODE.replace(b'\n',b'\r\n').rstrip(b'\r\n')
        self.path.write_bytes(original)
        result=self.seal()
        self.assertIn(b'AUTOXY_POSTPRINT_SUCCESS_END TOKEN=',self.path.read_bytes())
        self.assertIn(b'\r\n',self.path.read_bytes())
        self.assertEqual(result['status'],'SEALED_NOT_AUTHORIZED')


class PostPrintTerminalOrigin(unittest.TestCase):
    def setUp(self):
        self.engine=PostPrintEndOrigin()
        self.nonce='c'*64
        self.sha='a'*64
        self.filename='__AutoXY_RC16_'+'f'*24+'.gcode'
        self.events=[]

    def bind(self,**kwargs):
        args=dict(nonce=self.nonce,file_sha256=self.sha,
                  filename=self.filename,source_verified=True,
                  owner_armed=True,fresh_auto_alignment=True)
        args.update(kwargs)
        self.engine.bind(**args)

    def complete(self,**kwargs):
        def native():
            self.events.append('native_END_PRINT')
            self.events.append(self.engine.hook_readonly(
                cancellation_invalidation_confirmed=True,
                still_same_file=True,motors_enabled=True,
                vaoc_inactive=True,no_latched_fault=True))
        args=dict(nonce=self.nonce,file_sha256=self.sha,
                  filename=self.filename,from_sd_file=True,status='printing',
                  native_end_print=native)
        args.update(kwargs)
        return self.engine.run_success_end(**args)

    def test_verified_terminal_enters_hook_only_during_native_end(self):
        self.bind()
        self.assertFalse(self.engine.hook_readonly(
            cancellation_invalidation_confirmed=True,
            still_same_file=True,motors_enabled=True,
            vaoc_inactive=True,no_latched_fault=True)['passed_origin_and_system_guards'])
        result=self.complete()
        self.assertTrue(result['eligible_for_diagnostic_hook'])
        self.assertEqual(self.events[0],'native_END_PRINT')
        self.assertTrue(self.events[1]['passed_origin_and_system_guards'])
        self.assertFalse(self.events[1]['hardware_motion_authorized'])
        self.assertFalse(self.engine.hook_readonly(
            cancellation_invalidation_confirmed=True,
            still_same_file=True,motors_enabled=True,
            vaoc_inactive=True,no_latched_fault=True)['passed_origin_and_system_guards'])

    def test_cancel_end_cannot_make_an_opted_in_success_origin(self):
        self.bind()
        self.engine.cancel()
        response=self.complete()
        self.assertFalse(response['eligible_for_diagnostic_hook'])
        self.assertEqual(self.events[0],'native_END_PRINT')
        self.assertFalse(self.events[1]['passed_origin_and_system_guards'])

    def test_stale_file_and_wrong_token_do_not_skip_native_end(self):
        for bad in ({'nonce':'d'*64},{'file_sha256':'b'*64},
                    {'filename':'__AutoXY_RC16_'+'0'*24+'.gcode'},
                    {'status':'cancelled'},{'from_sd_file':False}):
            self.engine=PostPrintEndOrigin()
            self.events=[]
            self.bind()
            response=self.complete(**bad)
            self.assertFalse(response['eligible_for_diagnostic_hook'])
            self.assertEqual(self.events[0],'native_END_PRINT')
            self.assertFalse(self.events[1]['passed_origin_and_system_guards'])

    def test_cancellation_during_success_end_invalidates_hook(self):
        self.bind()
        def native():
            self.engine.cancel()
            self.events.append(self.engine.hook_readonly(
                cancellation_invalidation_confirmed=True,
                still_same_file=True,motors_enabled=True,
                vaoc_inactive=True,no_latched_fault=True))
        response=self.engine.run_success_end(
            nonce=self.nonce,file_sha256=self.sha,
            filename=self.filename,from_sd_file=True,status='printing',
            native_end_print=native)
        self.assertTrue(response['eligible_for_diagnostic_hook'])
        self.assertFalse(self.events[0]['passed_origin_and_system_guards'])

    def test_cancellation_interceptor_not_proven_means_no_hook(self):
        self.bind()
        def native():
            self.events.append(self.engine.hook_readonly(
                cancellation_invalidation_confirmed=False,
                still_same_file=True,motors_enabled=True,
                vaoc_inactive=True,no_latched_fault=True))
        self.engine.run_success_end(
            nonce=self.nonce,file_sha256=self.sha,
            filename=self.filename,from_sd_file=True,status='printing',
            native_end_print=native)
        self.assertFalse(self.events[0]['passed_origin_and_system_guards'])

    def test_failing_original_end_print_does_not_leave_origin_armed(self):
        self.bind()
        def broken():
            self.events.append('native')
            raise RuntimeError('native END_PRINT exception')
        with self.assertRaisesRegex(RuntimeError,'native END_PRINT exception'):
            self.engine.run_success_end(
                nonce=self.nonce,file_sha256=self.sha,
                filename=self.filename,from_sd_file=True,status='printing',
                native_end_print=broken)
        self.assertEqual(self.events,['native'])
        self.assertEqual(self.engine.status(),'COMPLETION_END_CALLED')
        self.assertFalse(self.engine._in_success_end)

    def test_cannot_bind_unverified_or_unauthorised_print(self):
        for kw in ({'source_verified':False},{'owner_armed':False},
                   {'fresh_auto_alignment':False},{'filename':'ordinary.gcode'}):
            with self.assertRaises(EndOriginRefused):
                self.bind(**kw)


if __name__=='__main__':
    unittest.main()
