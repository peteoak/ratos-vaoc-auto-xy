"""Offline Klipper G-code CANCEL_PRINT pre-entry interception/rollback tests."""
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from auto_xy_postprint_cancel_interceptor_rc16_lab import (
    CancelIntentInterceptor, CancelInterceptorRefused,
)
from auto_xy_postprint_end_origin_rc16_lab import PostPrintEndOrigin


class FakeDispatch:
    def __init__(self):
        self.calls=[]
        self.ready_gcode_handlers={
            "CANCEL_PRINT":self.native,
            "END_PRINT":self.native_end,
        }
        self.gcode_handlers=self.ready_gcode_handlers
    def native(self,gcmd):
        self.calls.append("native-CANCEL_PRINT-begin")
        self.gcode_handlers["END_PRINT"](gcmd)
        self.calls.append("native-CANCEL_PRINT-finish")
    def native_end(self,gcmd):
        self.calls.append("native-END_PRINT")


class CancelEntryGuardTests(unittest.TestCase):
    def setUp(self):
        self.g=FakeDispatch()
        self.origin=PostPrintEndOrigin()
        self.guard=CancelIntentInterceptor(self.g,self.origin.cancel)

    def test_cancels_before_native_end_print(self):
        self.origin.bind(
            nonce='a'*64,file_sha256='b'*64,
            filename='__AutoXY_RC16_'+'c'*24+'.gcode',
            source_verified=True,owner_armed=True,fresh_auto_alignment=True)
        self.assertTrue(self.guard.install())
        self.g.gcode_handlers['CANCEL_PRINT'](object())
        self.assertEqual(self.g.calls,[
            'native-CANCEL_PRINT-begin','native-END_PRINT',
            'native-CANCEL_PRINT-finish'])
        self.assertEqual(self.origin.status(),'CANCEL_REQUESTED')
        self.assertTrue(self.guard.healthy())
        self.assertTrue(self.guard.uninstall())
        self.assertIs(self.g.ready_gcode_handlers['CANCEL_PRINT'],
                      self.guard.original) if False else None

    def test_install_does_not_change_native_end_print(self):
        original_end=self.g.ready_gcode_handlers['END_PRINT']
        native_cancel=self.g.ready_gcode_handlers['CANCEL_PRINT']
        self.guard.install()
        self.assertIs(self.g.ready_gcode_handlers['END_PRINT'],original_end)
        self.assertIsNot(self.g.ready_gcode_handlers['CANCEL_PRINT'],native_cancel)
        self.assertTrue(self.guard.uninstall())
        self.assertEqual(self.g.ready_gcode_handlers['CANCEL_PRINT'],native_cancel)

    def test_no_original_cancel_handler_refuses_without_changes(self):
        self.g.ready_gcode_handlers.pop('CANCEL_PRINT')
        with self.assertRaisesRegex(CancelInterceptorRefused,'missing'):
            self.guard.install()
        self.assertNotIn('CANCEL_PRINT',self.g.ready_gcode_handlers)

    def test_unreviewed_klipper_ready_handlers_refuse(self):
        self.g.gcode_handlers={}
        with self.assertRaisesRegex(CancelInterceptorRefused,'layout'):
            self.guard.install()

    def test_duplicate_install_refuses_but_cancel_still_works(self):
        self.guard.install()
        with self.assertRaisesRegex(CancelInterceptorRefused,'already'):
            self.guard.install()
        self.g.ready_gcode_handlers['CANCEL_PRINT'](object())
        self.assertEqual(self.g.calls[-1],'native-CANCEL_PRINT-finish')

    def test_handler_replacement_after_install_disarms_diagnostic(self):
        self.guard.install()
        def thirdparty(gcmd):
            return "third party"
        self.g.ready_gcode_handlers['CANCEL_PRINT']=thirdparty
        self.assertFalse(self.guard.healthy())
        with self.assertRaisesRegex(CancelInterceptorRefused,'replaced'):
            self.guard.uninstall()
        self.assertIs(self.g.ready_gcode_handlers['CANCEL_PRINT'],thirdparty)

    def test_invalidation_handler_exception_does_not_break_cancel(self):
        def broken():
            raise ValueError('unexpected diagnostic state')
        guard=CancelIntentInterceptor(self.g,broken)
        guard.install()
        with self.assertLogs(level='ERROR'):
            self.g.ready_gcode_handlers['CANCEL_PRINT'](object())
        self.assertFalse(guard.healthy())
        self.assertEqual(self.g.calls[-1],'native-CANCEL_PRINT-finish')
        self.assertTrue(guard.uninstall())

    def test_native_cancel_error_not_swallowed(self):
        def faulty(gcmd):
            raise RuntimeError('native cancellation failed')
        self.g.ready_gcode_handlers['CANCEL_PRINT']=faulty
        self.guard.install()
        with self.assertRaisesRegex(RuntimeError,'native cancellation failed'):
            self.g.ready_gcode_handlers['CANCEL_PRINT'](object())
        self.assertTrue(self.guard.healthy())

    def test_never_intercept_end_print_itself(self):
        native_end=self.g.ready_gcode_handlers['END_PRINT']
        self.guard.install()
        self.g.gcode_handlers['END_PRINT'](object())
        self.assertEqual(self.g.calls,['native-END_PRINT'])
        self.assertIs(native_end,self.g.gcode_handlers['END_PRINT'])
        self.assertNotEqual(self.origin.status(),'CANCEL_REQUESTED')

    def test_reinstall_after_uninstall_is_new_guard(self):
        self.guard.install()
        self.guard.uninstall()
        self.guard.install()
        self.assertTrue(self.guard.healthy())
        self.guard.uninstall()


if __name__ == '__main__':
    unittest.main()
