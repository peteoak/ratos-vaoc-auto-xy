"""Native RatOS end-park hook interposer; zero real printer actions."""
import ast
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from auto_xy_postprint_user_end_hook_rc16 import (
    OwnerEndParkInterceptor,EndHookRefused)

class NativeHook(unittest.TestCase):
    def setUp(self):
        self.trace=[]
        self.dispatch=SimpleNamespace()
        self.dispatch.ready_gcode_handlers={
            '_USER_END_PRINT_PARK':
                lambda g:self.trace.append('ratOS_original_park_user_hook')}
        self.dispatch.gcode_handlers=self.dispatch.ready_gcode_handlers
        self.config={'gcode_macro _USER_END_PRINT_PARK':{'gcode':''}}
        self.printer=SimpleNamespace(lookup_object=lambda name:
            SimpleNamespace(get_status=lambda t:{'config':self.config}))
        self.interceptor=OwnerEndParkInterceptor(
            self.dispatch,self.printer,
            lambda g:self.trace.append('autoxy_one_shot_postprint'))
    def test_original_empty_native_hook_chained_exactly_once(self):
        self.assertTrue(self.interceptor.install())
        self.assertTrue(self.interceptor.healthy())
        self.dispatch.ready_gcode_handlers['_USER_END_PRINT_PARK'](object())
        self.assertEqual(self.trace,['ratOS_original_park_user_hook',
                                     'autoxy_one_shot_postprint'])
        self.assertTrue(self.interceptor.uninstall())
        self.dispatch.ready_gcode_handlers['_USER_END_PRINT_PARK'](object())
        self.assertEqual(self.trace[-1],'ratOS_original_park_user_hook')
    def test_nonempty_owner_hook_rejected_without_interposing(self):
        old=self.dispatch.ready_gcode_handlers['_USER_END_PRINT_PARK']
        self.config['gcode_macro _USER_END_PRINT_PARK']['gcode']='M118 personal hook'
        with self.assertRaisesRegex(EndHookRefused,'not empty'):
            self.interceptor.install()
        self.assertIs(self.dispatch.ready_gcode_handlers[
            '_USER_END_PRINT_PARK'],old)
    def test_unknown_Klipper_ready_layout_refused(self):
        self.dispatch.gcode_handlers={}
        with self.assertRaisesRegex(EndHookRefused,'Unknown Klipper'):
            self.interceptor.install()
        self.assertFalse(self.interceptor.healthy())
    def test_optional_error_does_not_stop_native_RatOS_end(self):
        def fail(g):raise ValueError('Fake optional camera refusal')
        self.interceptor.on_end=fail
        self.interceptor.install()
        self.assertIsNone(
            self.dispatch.ready_gcode_handlers['_USER_END_PRINT_PARK'](object()))
        self.assertEqual(self.trace,['ratOS_original_park_user_hook'])
        self.assertFalse(self.interceptor.healthy())
        self.assertTrue(self.interceptor.uninstall())
    def test_overwritten_hook_not_mutated_by_rollback(self):
        self.interceptor.install()
        self.dispatch.ready_gcode_handlers['_USER_END_PRINT_PARK']=lambda g:None
        with self.assertRaisesRegex(EndHookRefused,'overwritten'):
            self.interceptor.uninstall()
    def test_source_has_no_factory_END_PRINT_override(self):
        s=(ROOT/'src/auto_xy_postprint_user_end_hook_rc16.py').read_text()
        self.assertTrue(ast.parse(s,feature_version=(3,9)).body)
        self.assertNotIn("register_command('END_PRINT'",s)
        self.assertNotIn('M84',s.split('class OwnerEndParkInterceptor:')[-1])
        self.assertNotIn('SAVE_VARIABLE VARIABLE=',s)
if __name__=='__main__':unittest.main()
