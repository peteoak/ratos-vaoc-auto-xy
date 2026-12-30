"""Offline postprint final-only report validation: two independent T0/T1 pairs."""
import ast
from pathlib import Path
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from auto_xy_postprint_final_only_report_rc16 import final_only_report,Refuse

def sample():
    return {
        'status':'OBSERVED_FINAL_ONLY',
        'measurement_type':'ABSOLUTE_FINAL_NOZZLE_XY',
        'preprint_baseline_comparable':False,
        'drift_since_print_start_mm':None,
        'offsets_modified':False,'commissioning_modified':False,
        'native_vaoc_exit_verified':True,
        'capture_count':12,
        'readings_xy_mm':[[.005,-.006],[.006,-.008]],
        'camera_capture_evidence':[
            {'t0_sha256':'a'*64,'t1_sha256':'b'*64,
             'completed_monotonic_s':1.},
            {'t0_sha256':'c'*64,'t1_sha256':'d'*64,
             'completed_monotonic_s':2.},
        ],
    }

class Reporter(unittest.TestCase):
    def test_valid_two_observations_report_final_absolute_alignment(self):
        r=final_only_report(sample())
        self.assertEqual(r['status'],'FINAL_ALIGNMENT_IN_TOLERANCE')
        self.assertIsNone(r['drift_since_print_start_mm'])
        self.assertFalse(r['postprint_physical_observation_verified'])
        self.assertIn('Normal RatOS END_PRINT follows',r['operator_visible_text'])
        self.assertFalse(r['saved_offsets_modified'])

    def test_unverified_and_reused_photo_refused(self):
        o=sample()
        o['camera_capture_evidence'][1]['t1_sha256']='a'*64
        with self.assertRaisesRegex(Refuse,'REUSED_CAMERA_IMAGE'):
            final_only_report(o)

    def test_untrustworthy_camera_time_rejected(self):
        for value in (.99,1.,1.1,122.,float('nan')):
            with self.subTest(value=value):
                o=sample()
                o['camera_capture_evidence'][1]['completed_monotonic_s']=value
                with self.assertRaises(Refuse):final_only_report(o)

    def test_failed_vaoc_exit_and_camera_count_refused(self):
        for key,value,reason in (
            ('native_vaoc_exit_verified',False,'NATIVE_VAOC_EXIT_UNVERIFIED'),
            ('capture_count',11,'INCOMPLETE_T0_T1_T0'),
            ('offsets_modified',True,'OFFSETS_OR_COMMISSIONING'),
            ('commissioning_modified',True,'OFFSETS_OR_COMMISSIONING'),
            ('status','NOT_RUN','FINAL_ONLY_CAMERA_NOT_OBSERVED'),
            ('drift_since_print_start_mm',[0,0],'UNTRUSTED_OLD_BASELINE'),
            ('preprint_baseline_comparable',True,'UNTRUSTED_OLD_BASELINE')):
            o=sample()
            o[key]=value
            with self.subTest(key=key):
                with self.assertRaisesRegex(Refuse,reason):
                    final_only_report(o)

    def test_outside_tolerance_is_not_called_drift(self):
        o=sample()
        o['readings_xy_mm']=[[.042,-.006],[.043,-.007]]
        r=final_only_report(o)
        self.assertEqual(r['status'],'FINAL_ALIGNMENT_OUT_OF_TOLERANCE')
        self.assertIsNone(r['drift_since_print_start_mm'])

    def test_reading_divergence_is_unstable(self):
        o=sample()
        o['readings_xy_mm']=[[.005,-.006],[.065,-.007]]
        self.assertEqual(final_only_report(o)['status'],'UNSTABLE')

    def test_python39_no_motors_or_end_print_commands(self):
        s=(ROOT/'src/auto_xy_postprint_final_only_report_rc16.py').read_text()
        self.assertTrue(ast.parse(s,feature_version=(3,9)).body)
        for cmd in ('run_script_from_command(','register_command(','M84',
                    'SAVE_VARIABLE','_VAOC_SET_TOOL'):
            self.assertNotIn(cmd,s)
if __name__=='__main__':
    unittest.main()
