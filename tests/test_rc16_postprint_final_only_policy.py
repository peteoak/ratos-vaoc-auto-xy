"""Fail-closed final-only optical semantics, offline, never accesses hardware."""
import ast
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from auto_xy_postprint_final_only_policy_rc16 import (
    Refuse,final_only_preflight,classify_final_only)

def accepted():
    return dict(
        opted_in=True,same_protected_file=True,inline_nonce_verified=True,
        original_print_start_verified=True,model_start_marker_verified=True,
        print_state='printing',sd_active=True,native_vaoc_idle=True,
        xyz_homed=True,all_motion_motors_enabled=True,
        motor_monitor_proven=True,active_homing=False,
        motion_event_since_model_start=None,cancel_requested=False,
        klipper_ready=True,camera_commissioned=True,
        camera_temperature_safe=True,camera_vision_ready=True,
        camera_transform_valid=True,same_saved_offsets=True,
        clearance_acknowledged=True,report_is_print_start=True,
        original_end_print_preserved=True)

class FinalOnlyPolicy(unittest.TestCase):
    def test_real_printer_situation_historical_home_not_reused_for_drift(self):
        # The 15:13 owner's earlier startup event is deliberately NOT a
        # false claim of ongoing printing motion.
        event={'startup_motion_event':'homing:home_rails_begin',
               'poststart_motion_event':None}
        e=accepted()
        e['motion_event_since_model_start']=event['poststart_motion_event']
        result=final_only_preflight(e)
        self.assertEqual(result['classification'],'CURRENT_ABSOLUTE_XY_ONLY')
        self.assertFalse(result['preprint_baseline_comparable'])
        self.assertFalse(result['postprint_motion_authorized'])

    def test_every_positive_requirement_is_fail_closed(self):
        base=accepted()
        reasons={
            'opted_in':'OPERATOR_NOT_OPTED_IN',
            'same_protected_file':'PROTECTED_FILE_IDENTITY_LOST',
            'inline_nonce_verified':'INLINE_TOKEN_UNTRUSTED',
            'original_print_start_verified':'ORIGINAL_AUTOXY_GATE_NOT_VERIFIED',
            'model_start_marker_verified':'MODEL_START_MARKER_NOT_VERIFIED',
            'sd_active':'VIRTUAL_SD_NOT_ACTIVE',
            'native_vaoc_idle':'VAOC_ALREADY_ACTIVE',
            'xyz_homed':'CURRENT_XYZ_NOT_HOMED',
            'all_motion_motors_enabled':'MOTION_MOTOR_DISABLED',
            'motor_monitor_proven':'MOTOR_MONITOR_NOT_PROVEN',
            'klipper_ready':'KLIPPER_NOT_READY',
            'camera_commissioned':'CAMERA_NOT_COMMISSIONED',
            'camera_temperature_safe':'NOZZLE_TEMPERATURE_UNSAFE',
            'camera_vision_ready':'CAMERA_NOT_READY',
            'camera_transform_valid':'CAMERA_TRANSFORM_UNVERIFIED',
            'same_saved_offsets':'SAVED_OFFSETS_CHANGED',
            'clearance_acknowledged':'OWNER_CLEARANCE_NOT_ACKNOWLEDGED',
            'report_is_print_start':'NO_CURRENT_PRINT_AUTOXY_REPORT',
            'original_end_print_preserved':'NATIVE_END_PRINT_NOT_PRESERVED',
        }
        for key,reason in reasons.items():
            row=base.copy()
            row[key]=False
            with self.subTest(key=key):
                with self.assertRaisesRegex(Refuse,reason):
                    final_only_preflight(row)

    def test_late_home_off_cancel_homing_and_bad_print_state_refused(self):
        for key,value,reason in (
            ('motion_event_since_model_start','homing:home_rails_begin',
             'MODEL_PRINT_MOTOR_OR_HOMING_EVENT'),
            ('motion_event_since_model_start','stepper_enable:motor_off',
             'MODEL_PRINT_MOTOR_OR_HOMING_EVENT'),
            ('active_homing',True,'HOMING_IN_PROGRESS'),
            ('cancel_requested',True,'CANCELLATION_REQUESTED'),
            ('print_state','paused','NO_ACTIVE_PRINT'),
            ('print_state','complete','NO_ACTIVE_PRINT')
        ):
            row=accepted()
            row[key]=value
            with self.subTest(key=key,value=value):
                with self.assertRaisesRegex(Refuse,reason):
                    final_only_preflight(row)

    def test_bad_evidence_type_and_unknown_fields_refused(self):
        for mutation in (
            lambda d:d.pop('same_saved_offsets'),
            lambda d:d.update({'hidden_override':True}),
            lambda d:d.update({'sd_active':'true'}),
            lambda d:d.update({'print_state':None}),
        ):
            row=accepted()
            mutation(row)
            with self.assertRaises(Refuse):final_only_preflight(row)

    def test_two_stable_final_readings_are_in_tolerance_without_drift(self):
        result=classify_final_only(
            [(0.007,-0.008),(0.009,-0.009)],
            two_distinct_capture_sets=True,camera_exit_verified=True,
            offsets_unchanged=True)
        self.assertEqual(result['status'],'FINAL_ALIGNMENT_IN_TOLERANCE')
        self.assertIsNone(result['drift_since_print_start_mm'])
        self.assertFalse(result['preprint_baseline_comparable'])
        self.assertFalse(result['saved_offsets_modified'])

    def test_out_of_tolerance_not_named_drift(self):
        result=classify_final_only(
            [(0.038,-0.01),(0.04,-0.011)],
            two_distinct_capture_sets=True,camera_exit_verified=True,
            offsets_unchanged=True)
        self.assertEqual(result['status'],'FINAL_ALIGNMENT_OUT_OF_TOLERANCE')
        self.assertNotIn('pre_to_post_drift_xy_mm',result)

    def test_return_unstable_even_if_mean_within_tolerance(self):
        result=classify_final_only(
            [(0.015,0),(0.060,0)],
            two_distinct_capture_sets=True,camera_exit_verified=True,
            offsets_unchanged=True)
        self.assertEqual(result['status'],'UNSTABLE')

    def test_capture_exit_and_saved_offset_failures_refuse(self):
        for kwargs in (
            {'two_distinct_capture_sets':False,'camera_exit_verified':True,
             'offsets_unchanged':True},
            {'two_distinct_capture_sets':True,'camera_exit_verified':False,
             'offsets_unchanged':True},
            {'two_distinct_capture_sets':True,'camera_exit_verified':True,
             'offsets_unchanged':False},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(Refuse):
                    classify_final_only([(0,0),(0,0)],**kwargs)

    def test_nonfinite_and_incomplete_measurement_refused(self):
        for data in ([(float('nan'),0),(0,0)],
                     [(float('inf'),0),(0,0)],[(0,0)],
                     [(0,'0'),(0,0)]):
            with self.subTest(data=data):
                with self.assertRaises(Refuse):
                    classify_final_only(data,
                         two_distinct_capture_sets=True,
                         camera_exit_verified=True,offsets_unchanged=True)

    def test_python39_and_no_printer_actions(self):
        s=(ROOT/'src/auto_xy_postprint_final_only_policy_rc16.py').read_text()
        self.assertTrue(ast.parse(s,feature_version=(3,9)).body)
        for command in ('run_gcode(','run_script_from_command(',
                        'register_command(','SAVE_VARIABLE',
                        'M24','RESUME\n'):
            self.assertNotIn(command,s)

if __name__=='__main__':unittest.main()
