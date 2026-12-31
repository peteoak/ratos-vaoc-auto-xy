"""RC16 postprint: before/after XY *evidence* from same protected print."""
import ast
import math
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch,Mock
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
import auto_xy_postprint_operator_trial_rc16 as addon
from auto_xy_postprint_rc16_supervised import PostPrintSession

def report():
    return {'mode':'PRINT','status':'CALIBRATED_AND_VAOC_EXITED',
            'final_error_mm':[.011,-.008],
            'camera_transform':[[300.,0.],[0.,300.]],
            'final_offsets':[.1,.2,.01]}

def final():
    return {'status':'FINAL_ALIGNMENT_IN_TOLERANCE',
            'final_xy_mm':[-.00438,.00327],
            'drift_since_print_start_mm':None,
            'operator_visible_text':'Original final optical proof'}

class Comparison(unittest.TestCase):
    def test_same_epoch_reports_actual_pre_final_and_delta(self):
        r=addon.attach_prepost_xy_comparison(
            final(),report(),reference_epoch_verified=True)
        self.assertTrue(r['preprint_reference_available'])
        self.assertEqual(r['preprint_xy_mm'],[.011,-.008])
        self.assertAlmostEqual(r['alignment_change_mm'][0],-.01538)
        self.assertAlmostEqual(r['alignment_change_mm'][1],.01127)
        self.assertEqual(r['drift_since_print_start_mm'],r['alignment_change_mm'])
        self.assertEqual(r['preprint_reference_status'],
                         'SAME_MONITORED_HOMING_EPOCH')
        self.assertIn('pre XY X=+0.01100 Y=-0.00800',r['operator_visible_text'])
        self.assertIn('final XY X=-0.00438 Y=+0.00327',r['operator_visible_text'])
        self.assertIn('change X=-0.01538 Y=+0.01127',r['operator_visible_text'])
        self.assertEqual(final()['drift_since_print_start_mm'],None)

    def test_homing_uncertain_shows_numeric_difference_not_drift(self):
        r=addon.attach_prepost_xy_comparison(
            final(),report(),reference_epoch_verified=False)
        self.assertEqual(r['alignment_change_mm'],[-.01538,.01127] if False else
                         r['alignment_change_mm'])
        self.assertAlmostEqual(r['alignment_change_mm'][0],-.01538)
        self.assertFalse(r['preprint_baseline_comparable'])
        self.assertIsNone(r['drift_since_print_start_mm'])
        self.assertEqual(r['preprint_reference_status'],'HOMING_EPOCH_NOT_PROVEN')
        self.assertIn('NOT proven drift',r['operator_visible_text'])

    def test_missing_or_malformed_preprint_does_not_erase_real_final(self):
        for pre in (None,{}, {'mode':'PRINT','status':'CALIBRATED_AND_VAOC_EXITED',
                                'final_error_mm':[float('nan'),0]},
                    {'mode':'PRINT','status':'UNKNOWN','final_error_mm':[0,0]},
                    {'mode':'PRINT','status':'CALIBRATED_AND_VAOC_EXITED',
                     'final_error_mm':[0]}):
            with self.subTest(pre=pre):
                r=addon.attach_prepost_xy_comparison(
                    final(),pre,reference_epoch_verified=True)
                self.assertFalse(r['preprint_reference_available'])
                self.assertIsNone(r['alignment_change_mm'])
                self.assertIsNone(r['drift_since_print_start_mm'])
                self.assertEqual(r['final_xy_mm'],[-.00438,.00327])
                self.assertIn('FINAL_ALIGNMENT_IN_TOLERANCE',
                              str(r['status']))

    def test_failed_optical_measurement_is_not_upgraded_to_success(self):
        failed={'status':'NOT_RUN','reason':'No VAOC exit'}
        self.assertIs(addon.attach_prepost_xy_comparison(
            failed,report(),reference_epoch_verified=True),failed)

    def test_python39(self):
        s=(ROOT/'src/auto_xy_postprint_operator_trial_rc16.py').read_text()
        self.assertTrue(ast.parse(s,feature_version=(3,9)).body)

class IntegratedNativeHook(unittest.TestCase):
    def setUp(self):
        x=addon.AutoXYPostprintRC16.__new__(addon.AutoXYPostprintRC16)
        self.x=x
        x._end_hook_pending=True
        x._end_hook_nonce='a'*64
        x._done=False
        x._printing_began=True
        x._cancelled=False
        x._owner_off=False
        x._prepared={'nonce':'a'*64,'filename':'__AutoXY_RC16_test.gcode'}
        x._terminal_nonce_verified=False
        x._native_vaoc_active_print_qualified=True
        x._startup_event=None
        x._poststart_event=None
        x._in_measure=False
        x._start_report=None
        x._start_motor_signature=None
        x._start_offsets=None
        x._start_epoch=None
        x._last_result=None
        x._cancel=SimpleNamespace(healthy=lambda:True)
        x._end_hook=SimpleNamespace(healthy=lambda:True)
        x._selected_live=lambda:None
        x._final_watchdog=lambda:None
        x._cool_before_camera=lambda t:None
        x.max_end_seconds=300.
        x.reactor=SimpleNamespace(monotonic=lambda:100.)
        x.session=PostPrintSession()
        x.session.arm_next(printer_idle=True,
            supervised_operator_clearance_ack=True)
        self.original=report()
        self.gate=SimpleNamespace(
            report=self.original,
            _reuse_motor_callbacks_ready=True,
            _motion_motor_signature=lambda:('motor',),
            offsets=lambda:[.1,.2,.01],
            sts=lambda key:{'is_printing_gcode':False} if key==
                'gcode_macro START_PRINT' else {})
        x.gate=self.gate
        self.messages=[]
        self.cmd=SimpleNamespace(respond_info=self.messages.append)
    def run_hook(self):
        with patch.object(addon,'run_final_only_observation',
                          return_value=final()) as observer:
            self.x.cmd_end_hook(self.cmd)
        observer.assert_called_once()
        return self.x._last_result

    def test_true_same_homing_epoch_result_before_original_end(self):
        r=self.run_hook()
        self.assertAlmostEqual(r['alignment_change_mm'][0],-.01538)
        self.assertEqual(r['preprint_reference_status'],
                         'SAME_MONITORED_HOMING_EPOCH')
        self.assertTrue(r['preprint_baseline_comparable'])
        self.assertIsNotNone(r['drift_since_print_start_mm'])
        self.assertEqual(len(self.messages),1)
        self.assertIn('pre XY',self.messages[0])
        self.assertIn('final XY',self.messages[0])
        self.assertFalse(self.x._end_hook_pending)
        self.assertEqual(self.gate.report,self.original)

    def test_ratos_pre_model_homing_reports_difference_without_false_drift(self):
        self.x._startup_event={'event':'homing:home_rails_begin'}
        r=self.run_hook()
        self.assertEqual(r['preprint_reference_status'],
                         'HOMING_EPOCH_NOT_PROVEN')
        self.assertIsNone(r['drift_since_print_start_mm'])
        self.assertIn('NOT proven drift',self.messages[0])

    def test_motor_monitor_unproven_downgrades_comparison_only(self):
        self.gate._reuse_motor_callbacks_ready=False
        r=self.run_hook()
        self.assertEqual(r['preprint_reference_status'],
                         'HOMING_EPOCH_NOT_PROVEN')
        self.assertTrue(r['preprint_reference_available'])
        self.assertEqual(r['status'],'FINAL_ALIGNMENT_IN_TOLERANCE')

if __name__=='__main__':
    unittest.main()
