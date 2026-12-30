"""Native RatOS VAOC macro evidence refuses unsafe printing-context assumptions."""
import ast
from pathlib import Path
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from auto_xy_postprint_native_macro_audit_rc16 import classify_active_macros

def make(start):
    names=('_VAOC_START','_START_VAOC','_VAOC_END','_VAOC_LOAD_TOOL','_VAOC_MOVE')
    return {'gcode_macro '+name:{'gcode':(
        start if name=='_START_VAOC' else 'M400')}
        for name in names}

class NativeMacroSafety(unittest.TestCase):
    def test_ratos_actual_nonprinting_start_recipe_is_a_blocker(self):
        c=make('MAYBE_HOME\nSAVE_GCODE_STATE NAME=vaoc_state\n'
               'SET_GCODE_OFFSET X=0 Y=0 Z=0\n'
               'RESET_NAMED_OFFSET EVENT=reset_all\n'
               'SET_DUAL_CARRIAGE CARRIAGE=0 MODE=PRIMARY\n'
               'G1 X130 Y30')
        result=classify_active_macros(c)
        self.assertTrue(result['unsafe_native_start_behaviour_detected'])
        self.assertFalse(result['active_print_camera_motion_authorized'])
        self.assertTrue(result['macros']['_START_VAOC']['risk']['can_rehome'])
        self.assertTrue(result['macros']['_START_VAOC']['risk']['changes_offsets'])
        self.assertTrue(result['macros']['_START_VAOC']['risk']['changes_idex_mode'])
        self.assertNotIn('MAYBE_HOME',str(result))

    def test_missing_macros_fail_closed(self):
        r=classify_active_macros({})
        self.assertFalse(r['all_required_macros_present'])
        self.assertFalse(r['native_vaoc_assumed_safe_during_active_print'])
        self.assertTrue(r['unsafe_native_start_behaviour_detected'])

    def test_custom_minimal_macro_is_review_only_not_permission(self):
        r=classify_active_macros(make('NOZZLE_CALIBRATION_LIGHT_ON'))
        self.assertFalse(r['unsafe_native_start_behaviour_detected'])
        self.assertFalse(r['active_print_camera_motion_authorized'])
        self.assertIn('REVIEW_CUSTOM_MACROS',r['next_action'])

    def test_no_macro_text_leaks_and_python39(self):
        r=classify_active_macros(make('G1 X1234.5'))
        self.assertNotIn('1234.5',str(r))
        for path in ('src/auto_xy_postprint_native_macro_audit_rc16.py',
                     'scripts/rc16_postprint_native_macro_readonly.py'):
            self.assertTrue(ast.parse((ROOT/path).read_text(),
                                      feature_version=(3,9)).body)

    def test_no_macro_exec_or_motion_code_in_read_only_script(self):
        s=(ROOT/'scripts/rc16_postprint_native_macro_readonly.py').read_text()
        for needle in ('/printer/gcode/script','run_script_from_command(',
                       'systemctl restart','SAVE_VARIABLE VARIABLE=',
                       '.write_bytes(','_VAOC_START\\n'):
            self.assertNotIn(needle,s)

if __name__=='__main__':
    unittest.main()
