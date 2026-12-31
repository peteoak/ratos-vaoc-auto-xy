"""Detailed nozzle XY positions: real camera-centre geometry, no fake machine XYZ.

All tests are math-only or mock existing camera captures; no device access.
"""
import ast
import copy
from pathlib import Path
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from auto_xy_postprint_operator_trial_rc16 import (
    attach_prepost_xy_comparison, _original_preprint_centres_px)
from auto_xy_postprint_final_only_camera_rc16 import (
    _centres_for_verified_postprint, PostPrintCameraRefused)
from auto_xy_postprint_final_only_report_rc16 import final_only_report

def capture_centres(label, first, second, returned):
    result=[]
    for tag,tool,xy in (
            ('t0_start',0,first),('t1',1,second),('t0_return',0,returned)):
        for suffix in ('a','b'):
            result.append({
                'label':label+'_'+tag+'_'+suffix,'tool':tool,
                'center_px':list(xy),'sha256':'a'*64})
    return result

def original():
    return {
        'mode':'PRINT','status':'CALIBRATED_AND_VAOC_EXITED',
        'final_error_mm':[.00767,.00433],
        'camera_transform':[[300.,0.],[0.,300.]],
        'measurements':[{'label':'verify_06',
                         'error_mm':[.00767,.00433]}],
        'captures':capture_centres(
            'verify_06',[640.,480.],[642.301,481.299],[640.,480.]),
    }

def final():
    # Postprint absolute T0 = 1.2px right, .6px upward relative
    # preprint T0; T1 is 0.04942mm X, 0.00552mm Y from post T0.
    return {
        'status':'FINAL_ALIGNMENT_OUT_OF_TOLERANCE',
        'final_xy_mm':[.04942,.00552],
        'operator_visible_text':'Previous compact real measurement',
        'postprint_tool_centres_px':{
            'coordinate_frame':'STATIONARY_CAMERA_PIXELS',
            'independent_measurements':2,
            't0_px':[641.2,479.4],
            't1_px':[656.026,481.056],
        }
    }

class Positions(unittest.TestCase):
    def test_rich_output_contains_each_nozzle_and_original_offset(self):
        r=attach_prepost_xy_comparison(
            final(),original(),reference_epoch_verified=False)
        text=r['operator_visible_text']
        self.assertIn('FINAL_ALIGNMENT_OUT_OF_TOLERANCE',text)
        self.assertIn('BEFORE print: T0 X=+0.00000 Y=+0.00000',text)
        self.assertIn('T1 X=+0.00767 Y=+0.00433',text)
        self.assertIn('AFTER print:  T0 X=+0.00400 Y=-0.00200',text)
        self.assertIn('T1 X=+0.05342 Y=+0.00352',text)
        self.assertIn('T0 movement from original: X=+0.00400 Y=-0.00200',text)
        self.assertIn('T1 movement from original: X=+0.04575 Y=-0.00081',text)
        self.assertIn('BEFORE X=+0.00767 Y=+0.00433',text)
        self.assertIn('AFTER X=+0.04942 Y=+0.00552',text)
        self.assertIn('difference: X=+0.04175 Y=+0.00119',text)
        self.assertIn('NOT proven drift',text)
        self.assertEqual(r['camera_origin'],'VERIFIED_PREPRINT_T0_POSITION')
        self.assertAlmostEqual(r['t0_position_change_mm'][0],.004)
        self.assertAlmostEqual(r['t1_position_change_mm'][0],.04575)
        self.assertIsNone(r['drift_since_print_start_mm'])
        self.assertNotIn('machine X=112',text)

    def test_same_epoch_changes_wording_not_individual_measurements(self):
        r=attach_prepost_xy_comparison(
            final(),original(),reference_epoch_verified=True)
        self.assertIn('same monitored homing epoch',r['operator_visible_text'])
        self.assertEqual(r['drift_since_print_start_mm'],
                         r['alignment_change_mm'])

    def test_missing_preprint_camera_images_preserves_real_tolerance_result(self):
        data=original()
        del data['captures']
        r=attach_prepost_xy_comparison(
            final(),data,reference_epoch_verified=False)
        self.assertNotIn('camera_origin',r)
        self.assertIn('pre XY',r['operator_visible_text'])
        self.assertIn('final XY',r['operator_visible_text'])
        self.assertEqual(r['status'],'FINAL_ALIGNMENT_OUT_OF_TOLERANCE')

    def test_no_source_match_cannot_make_up_tool_positions(self):
        data=original()
        data['measurements']=[{'label':'old','error_mm':[.09,0]}]
        r=attach_prepost_xy_comparison(
            final(),data,reference_epoch_verified=False)
        self.assertNotIn('nozzle_positions_relative_to_preprint_t0_mm',r)

    def test_bad_camera_transform_or_inconsistent_final_pixel_offset_falls_back(self):
        for thing in ('matrix','offset','nan','other_frame'):
            with self.subTest(thing=thing):
                pre=original(); post=final()
                if thing=='matrix':pre['camera_transform']=[[0.,0.],[0.,0.]]
                if thing=='offset':post['postprint_tool_centres_px']['t1_px'][0]+=50
                if thing=='nan':post['postprint_tool_centres_px']['t0_px'][0]=float('nan')
                if thing=='other_frame':post['postprint_tool_centres_px']['coordinate_frame']='MACHINE'
                r=attach_prepost_xy_comparison(
                    post,pre,reference_epoch_verified=True)
                self.assertNotIn('camera_origin',r)
                self.assertIn('pre XY',r['operator_visible_text'])
                self.assertEqual(r['final_xy_mm'],[.04942,.00552])

    def test_shipped_preprint_capture_labels_resolved(self):
        pre=original()
        match=_original_preprint_centres_px(pre)
        self.assertEqual(match['t0_px'],[640.,480.])
        self.assertEqual(match['t1_px'],[642.301,481.299])
        pre['captures'][0]['tool']=1
        with self.assertRaisesRegex(ValueError,'incomplete'):
            _original_preprint_centres_px(pre)

    def test_postprint_existing_twelve_images_resolve_to_two_separate_sets(self):
        a=capture_centres('postprint_xy_01',
                          [641.2,479.4],[656.026,481.056],[641.2,479.4])
        z=capture_centres('postprint_xy_02',
                          [641.2,479.4],[656.026,481.056],[641.2,479.4])
        output=_centres_for_verified_postprint(a+z)
        self.assertEqual(len(output),2)
        self.assertEqual(output[0]['t0_start_px'],[641.2,479.4])
        self.assertEqual(output[1]['t1_px'],[656.026,481.056])
        z[2]['tool']=0
        with self.assertRaisesRegex(PostPrintCameraRefused,'order'):
            _centres_for_verified_postprint(a+z)

    def test_report_aggregates_verified_sets_without_extra_motion(self):
        observed={
            'status':'OBSERVED_FINAL_ONLY',
            'measurement_type':'ABSOLUTE_FINAL_NOZZLE_XY',
            'preprint_baseline_comparable':False,
            'drift_since_print_start_mm':None,
            'offsets_modified':False,'commissioning_modified':False,
            'native_vaoc_exit_verified':True,'capture_count':12,
            'readings_xy_mm':[[.04942,.00552],[.04942,.00552]],
            'camera_capture_evidence':[
                {'t0_sha256':'a'*64,'t1_sha256':'b'*64,
                 'completed_monotonic_s':1.},
                {'t0_sha256':'c'*64,'t1_sha256':'d'*64,
                 'completed_monotonic_s':2.},
            ],
            'camera_tool_centres_px':[
                {'t0_start_px':[641.2,479.4],
                 't0_return_px':[641.2,479.4],
                 't1_px':[656.026,481.056]},
                {'t0_start_px':[641.2,479.4],
                 't0_return_px':[641.2,479.4],
                 't1_px':[656.026,481.056]},
            ]
        }
        report=final_only_report(observed)
        self.assertEqual(report['status'],'FINAL_ALIGNMENT_OUT_OF_TOLERANCE')
        self.assertEqual(report['postprint_tool_centres_px']['t0_px'],
                         [641.2,479.4])
        self.assertEqual(report['postprint_tool_centres_px']['t1_px'],
                         [656.026,481.056])
        self.assertIsNone(report['drift_since_print_start_mm'])
        self.assertTrue(ast.parse((ROOT/'src/auto_xy_postprint_operator_trial_rc16.py').read_text(),
                                  feature_version=(3,9)).body)
if __name__=='__main__':
    unittest.main()
