"""Exact RatOS owner END_PRINT macro order: source-only no printer access."""
import ast
import contextlib
import importlib.util
import io
import json
from pathlib import Path
from unittest.mock import patch
import unittest
ROOT=Path(__file__).resolve().parents[1]
PATH=ROOT/'scripts/rc16_postprint_native_macro_readonly.py'
spec=importlib.util.spec_from_file_location('ratos_native_order',PATH)
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
class ReadonlyMacroOrder(unittest.TestCase):
    def setUp(self):
        self.macros={
            'gcode_macro END_PRINT':{'gcode':
                'SET_GCODE_VARIABLE MACRO=START_PRINT VARIABLE=is_printing_gcode VALUE=False\n'
                '_USER_END_PRINT_PARK\n'
                '_END_PRINT_PARK\n'
                'DISABLE_MOTORS\n'},
            'gcode_macro _USER_END_PRINT_PARK':{'gcode':''}}
        for n in m.NAMES:
            self.macros.setdefault('gcode_macro '+n,{'gcode':'M400'})
        self.status={
            'configfile':{'config':self.macros},
            'print_stats':{'state':'complete'},
            'virtual_sdcard':{'is_active':False}}
        self.io=patch.object(m,'get',side_effect=lambda path:
            {'state':'ready'} if path=='/printer/info'
            else {'status':self.status})
        self.io.start()
        self.addCleanup(self.io.stop)
    def report(self):
        out=io.StringIO()
        with contextlib.redirect_stdout(out):
            m.main()
        return json.loads(out.getvalue())
    def test_custom_owner_idex_disable_motors_order_supported(self):
        x=self.report()
        y=x['end_print_macro_structure']
        self.assertTrue(y['original_user_hook_called'])
        self.assertTrue(y['original_user_hook_empty'])
        self.assertTrue(y['print_flag_resets_before_hook'])
        self.assertTrue(y['native_park_called_after_user_hook'])
        self.assertTrue(y['motors_off_after_user_hook_and_park'])
        self.assertEqual(y['motor_off_tokens_after_park'],['DISABLE_MOTORS'])
        self.assertFalse(y['source_text_exposed'])
        self.assertNotIn('SET_GCODE_VARIABLE MACRO=START_PRINT',json.dumps(x))
    def test_missing_native_park_does_not_match_user_hook_substring(self):
        self.macros['gcode_macro END_PRINT']['gcode']=(
            'SET_GCODE_VARIABLE MACRO=START_PRINT VARIABLE=is_printing_gcode VALUE=False\n'
            '_USER_END_PRINT_PARK\nDISABLE_MOTORS\n')
        x=self.report()['end_print_macro_structure']
        self.assertTrue(x['original_user_hook_called'])
        self.assertFalse(x['native_park_called_after_user_hook'])
        self.assertFalse(x['motors_off_after_user_hook_and_park'])
    def test_motor_off_before_hook_is_not_valid_native_motion_order(self):
        self.macros['gcode_macro END_PRINT']['gcode']=(
            'SET_GCODE_VARIABLE MACRO=START_PRINT VARIABLE=is_printing_gcode VALUE=False\n'
            'DISABLE_MOTORS\n_USER_END_PRINT_PARK\n_END_PRINT_PARK\n')
        self.assertFalse(self.report()['end_print_macro_structure']
                         ['motors_off_after_user_hook_and_park'])
    def test_python39_and_script_no_unauthorized_motion(self):
        data=PATH.read_text()
        self.assertTrue(ast.parse(data,feature_version=(3,9)).body)
        for s in ('/printer/gcode/script','sudo','systemctl restart',
                  'SAVE_VARIABLE VARIABLE='):
            self.assertNotIn(s,data)
if __name__=='__main__':unittest.main()
