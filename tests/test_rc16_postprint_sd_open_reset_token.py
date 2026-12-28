"""RC16 PostPrint: the native virtual-SD OPEN reset must retain sealed token.

All tests use detached Python class instances and mocked event state. Never
opens printer ports, prints G-code, moves motors, restarts Klipper or changes
printer files. The real Klipper SD reset ordering is explicitly stated in
the authoritative RC16 handoff (native SD file selection resets old file).
"""
import ast
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
import auto_xy_postprint_rc16_sdreset_rc16 as addon
import auto_xy_ratos_handoff_rc16_postprint_sdreset_rc16 as handoff

NAME='__AutoXY_RC16_'+'a'*24+'.gcode'
NONCE='b'*64

class NozzlePostprintOpenReset(unittest.TestCase):
    def fixture(self):
        obj=addon.AutoXYPostprintRC16.__new__(addon.AutoXYPostprintRC16)
        obj._prepared={'filename':NAME,'sha':'c'*64,'nonce':NONCE}
        obj._handoff=SimpleNamespace(busy=True)
        obj._hook_installed=True
        obj._expected_sd_open=None
        obj._expected_sd_open_reset_seen=False
        obj._end_active=False
        obj._start_epoch=None
        obj._start_motor_signature=None
        obj._next_print_refused=''
        obj._last_result=None
        obj.session=SimpleNamespace(abandon=Mock(),off=Mock())
        obj.origin=SimpleNamespace(invalidate=Mock())
        return obj

    def test_source_syntax_python39(self):
        for name in ('auto_xy_postprint_rc16_sdreset_rc16.py',
                     'auto_xy_ratos_handoff_rc16_postprint_sdreset_rc16.py'):
            self.assertTrue(ast.parse(
                (ROOT/'src'/name).read_text(),
                feature_version=(3,9)).body)

    def test_exact_first_open_reset_preserves_prepared_nonce(self):
        x=self.fixture()
        x.begin_native_sd_open(NAME)
        x._invalidate_on_event('virtual_sdcard:reset_file')
        self.assertIsNotNone(x._prepared)
        self.assertEqual(x._prepared['nonce'],NONCE)
        self.assertTrue(x._expected_sd_open_reset_seen)
        self.assertFalse(x.session.abandon.called)
        x.end_native_sd_open()
        self.assertIsNone(x._expected_sd_open)

    def test_authenticated_final_token_after_file_open_can_run_native_end(self):
        x=self.fixture()
        x.enabled=True
        x.gcode=SimpleNamespace(run_script_from_command=Mock())
        x._live_selected=Mock(return_value={'is_active':True})
        x.origin._bound=None
        x.session.status=lambda:{'active':False}
        cmd=SimpleNamespace(
            get=lambda name,default='': NONCE if name=='TOKEN' else default,
            error=lambda why:RuntimeError(why))
        x.begin_native_sd_open(NAME)
        x._invalidate_on_event('virtual_sdcard:reset_file')
        x.end_native_sd_open()
        # Before this fix, the initial native SD open reset had cleared
        # the prepared token and the real terminal callback rejected it.
        x.cmd_success_end(cmd)
        x.gcode.run_script_from_command.assert_called_once_with('END_PRINT')
        self.assertEqual(x._last_result['status'],'NOT_RUN')
        self.assertIsNone(x._prepared)

    def test_later_genuine_reset_invalidates_even_same_filename(self):
        x=self.fixture()
        x.begin_native_sd_open(NAME)
        x._invalidate_on_event('virtual_sdcard:reset_file')
        x.end_native_sd_open()
        x._invalidate_on_event('virtual_sdcard:reset_file')
        self.assertIsNone(x._prepared)
        x.session.abandon.assert_called()
        x.origin.invalidate.assert_called()

    def test_double_reset_during_open_never_receives_second_exception(self):
        x=self.fixture()
        x.begin_native_sd_open(NAME)
        x._invalidate_on_event('virtual_sdcard:reset_file')
        x._invalidate_on_event('virtual_sdcard:reset_file')
        self.assertIsNone(x._prepared)
        self.assertIsNone(x._expected_sd_open)

    def test_unrelated_file_or_unknown_busy_refused(self):
        for variation in ('wrong-name','not-busy','not-hooked','unprepared'):
            x=self.fixture()
            if variation=='wrong-name':
                wanted='__AutoXY_RC16_'+'z'*24+'.gcode'
            else:
                wanted=NAME
            if variation=='not-busy':x._handoff.busy=False
            if variation=='not-hooked':x._hook_installed=False
            if variation=='unprepared':x._prepared=None
            with self.subTest(variation=variation):
                with self.assertRaises(addon.PostprintRefusal):
                    x.begin_native_sd_open(wanted)
                self.assertIsNone(x._expected_sd_open)

    def test_cancel_before_or_during_open_always_clears(self):
        x=self.fixture()
        x.begin_native_sd_open(NAME)
        x._on_cancel_requested()
        self.assertIsNone(x._prepared)
        self.assertIsNone(x._expected_sd_open)
        self.assertEqual(x._last_result['status'],'NOT_RUN')
        x.session.abandon.assert_called()

    def test_homing_and_motor_off_never_allow_diagnostic_afterwards(self):
        for ev in ('homing:home_rails_begin','stepper_enable:motor_off'):
            x=self.fixture()
            x.begin_native_sd_open(NAME)
            x._invalidate_on_event(ev)
            # Existing code deliberately retains terminal token so normal
            # END_PRINT remains possible, but never retains optical approval.
            self.assertEqual(x._prepared['nonce'],NONCE)
            x.session.abandon.assert_called()
            self.assertIsNone(x._expected_sd_open)

    def test_open_error_clears_exception_and_discards_prepared(self):
        x=self.fixture()
        x.begin_native_sd_open(NAME)
        x.end_native_sd_open()
        x.discard_unselected_print('NATIVE_SD_OPEN_REFUSED')
        self.assertIsNone(x._expected_sd_open)
        self.assertIsNone(x._prepared)
        x.session.off.assert_called_once()
        x.origin.invalidate.assert_called()

    def test_handoff_source_has_scoped_try_finally_cleanup(self):
        source=(ROOT/'src/auto_xy_ratos_handoff_rc16_postprint_sdreset_rc16.py').read_text()
        start=source.index('postprint.begin_native_sd_open(stage_name)')
        stop=source.index('handed_to_sd = True',start)
        section=source[start:stop]
        self.assertIn('try:',section)
        self.assertIn('finally:',section)
        self.assertLess(section.index('begin_native_sd_open'),
                        section.index('_authorised_sd_open('))
        self.assertLess(section.index('_authorised_sd_open('),
                        section.index('end_native_sd_open()'))
        self.assertNotIn('AUTOXY_PRINT_CONTINUE',section)

if __name__=='__main__':
    unittest.main()
