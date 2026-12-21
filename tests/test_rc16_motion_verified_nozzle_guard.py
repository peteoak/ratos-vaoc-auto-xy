"""Opt-in RC16 motion-proven nozzle guard. Synthetic data, no private images.

The static commissioned 96px detection still authorizes initial samples.
Predicted extended captures require a plausible prior observed movement,
a tightened 12px centre bound, and TWO independent agreeing frames.
"""
import importlib.util
import math
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np

ROOT=Path(__file__).resolve().parents[1]

def load(name,path):
    spec=importlib.util.spec_from_file_location(name,ROOT/path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

gate=load('motion_guard_gate','src/auto_xy_gate_rc16_motion.py')
det=load('motion_guard_detector','src/auto_xy_detector_rc16_motion.py')


class MotionProvenGateTests(unittest.TestCase):
    def make_gate(self):
        obj=object.__new__(gate.AutoXYGate)
        obj.motion_verified_guard=True
        obj._commission_data={
            'tool0':{'registration_center_px':[960.,546.]},
            'tool1':{'registration_center_px':[954.,546.]}}
        obj._motion_x_zero={1:[952.,587.]}
        obj._scale_axis_baselines={0:{'y':{'slope':[-6.0,-296.0]}}}
        obj.camera_pair_gap=.8
        obj.report={'captures':[]}
        obj._proofs=[]
        obj.record=lambda kind,**fields:obj._proofs.append((kind,fields))
        return obj

    def test_existing_accepted_axis_samples_predict_last_extreme(self):
        g=self.make_gate()
        points=[(-.2,[960.,545.]),(0.,[961.,485.])]
        proposal=g._motion_prediction_for_sample(0,'y',.2,points)
        self.assertEqual(proposal['source'],'two_accepted_axis_positions')
        np.testing.assert_allclose(proposal['center'],[962.,425.])
        self.assertEqual(proposal['tool'],0)

    def test_existing_t0_y_fit_and_t1_x_zero_predict_first_t1_y_sample(self):
        g=self.make_gate()
        proposed=g._motion_prediction_for_sample(1,'y',-.2,[])
        self.assertEqual(proposed['source'],'verified_t0_y_vector_plus_t1_x_zero')
        np.testing.assert_allclose(proposed['center'],[953.2,646.2])

    def test_default_does_not_use_provisional_position(self):
        g=self.make_gate()
        g.motion_verified_guard=False
        self.assertIsNone(g._motion_prediction_for_sample(0,'y',.2,
                           [(-.2,[960.,545.]),(0.,[961.,485.])]))

    def test_original_guard_inside_84px_is_unchanged(self):
        g=self.make_gate()
        self.assertIsNone(g._motion_prediction_for_sample(0,'y',.2,
                          [(-.2,[960.,600.]),(0.,[960.,540.])]))

    def test_stationary_reflection_does_not_provide_motion_proof(self):
        g=self.make_gate()
        with self.assertRaisesRegex(gate.GateAbort,'inconsistent'):
            g._motion_prediction_for_sample(0,'y',.2,
                  [(-.2,[960.,545.]),(0.,[960.,544.])])

    def test_unrealistic_displacement_refused(self):
        g=self.make_gate()
        with self.assertRaisesRegex(gate.GateAbort,'inconsistent'):
            g._motion_prediction_for_sample(0,'y',.2,
                  [(-.2,[960.,545.]),(0.,[960.,385.])])

    def test_no_cross_tool_y_prediction_without_prior_verified_t0_axis(self):
        g=self.make_gate()
        g._scale_axis_baselines.clear()
        self.assertIsNone(g._motion_prediction_for_sample(1,'y',-.2,[]))

    def test_two_independent_nearby_frames_are_required_for_provisional_result(self):
        g=self.make_gate()
        src=[[960.0,425.0],[961.25,425.0]]
        radius=[151.0,151.5]
        def capture(label,**kw):
            idx=len(g.report['captures'])
            self.assertEqual(kw['motion_center'],[960.,424.])
            g.report['captures'].append({'radius_px':radius[idx]})
            return src[idx]
        g.worker_capture=capture
        result=g._confirmed_motion_capture('cal_t0_y_+0.2',None,
                 {'tool':0,'axis':'y','position_mm':.2,
                  'center':[960.,424.], 'source':'two_accepted_axis_positions'})
        np.testing.assert_allclose(result,[960.625,425.])
        self.assertEqual(len(g.report['captures']),2)
        self.assertEqual(len(g._proofs),1)

    def test_blob_with_changing_location_or_radius_refused(self):
        g=self.make_gate()
        src=[[958.,424.],[949.,437.]]
        radius=[150.,164.]
        def capture(label,**kw):
            idx=len(g.report['captures'])
            g.report['captures'].append({'radius_px':radius[idx]})
            return src[idx]
        g.worker_capture=capture
        with self.assertRaisesRegex(gate.GateAbort,'inconsistent'):
            g._confirmed_motion_capture('cal_t0_y_+0.2',None,
                 {'tool':0,'axis':'y','position_mm':.2,'center':[960.,424.],
                  'source':'two_accepted_axis_positions'})
        self.assertFalse(g._proofs)

    def test_cross_tool_prior_with_bad_y_scale_is_refused(self):
        g=self.make_gate()
        g._scale_axis_baselines[0]['y']['slope']=[0.,900.]
        with self.assertRaisesRegex(gate.GateAbort,'usable'):
            g._motion_prediction_for_sample(1,'y',-.2,[])


class NarrowDetectorTests(unittest.TestCase):
    def test_original_96px_policy_preserved(self):
        gray=np.full((640,640),100,dtype=np.uint8)
        response=np.array([[[260.,260.,150.]]],dtype=np.float32)
        with patch.object(det.cv2,'HoughCircles',return_value=response):
            good=det._hough(gray,0,0,(115,185),expected_center=np.array([320.,320.]),
                            expected_radius=151.)
            self.assertIsNotNone(good)
            self.assertLessEqual(np.linalg.norm(good[:2]-[320.,320.]),96.)

    def test_predicted_12px_guard_excludes_static_camera_artifact(self):
        gray=np.full((640,640),100,dtype=np.uint8)
        response=np.array([[[250.,250.,150.]]],dtype=np.float32)
        with patch.object(det.cv2,'HoughCircles',return_value=response):
            self.assertIsNone(det._hough(
                gray,0,0,(115,185),expected_center=np.array([320.,320.]),
                expected_radius=151.,expected_center_limit_px=12.))

    def test_predicted_center_admits_motion_correct_circle_at_12px(self):
        gray=np.full((640,640),100,dtype=np.uint8)
        response=np.array([[[250.,250.,150.]]],dtype=np.float32)
        with patch.object(det.cv2,'HoughCircles',return_value=response):
            accepted=det._hough(
                gray,0,0,(115,185),expected_center=np.array([249.,253.]),
                expected_radius=151.,expected_center_limit_px=12.)
        self.assertIsNotNone(accepted)

    def test_multiple_predicted_circles_still_fail_ambiguity(self):
        gray=np.full((640,640),100,dtype=np.uint8)
        response=np.array([[[250.,250.,150.],[259.,250.,151.]]],dtype=np.float32)
        with patch.object(det.cv2,'HoughCircles',return_value=response):
            with self.assertRaisesRegex(ValueError,'Ambiguous camera ROI'):
                det._hough(gray,0,0,(115,185),expected_center=np.array([254.,250.]),
                           expected_radius=151.,expected_center_limit_px=12.)

    def test_motion_centre_radius_bound_remains_independent(self):
        gray=np.full((640,640),100,dtype=np.uint8)
        response=np.array([[[250.,250.,178.]]],dtype=np.float32)
        with patch.object(det.cv2,'HoughCircles',return_value=response):
            self.assertIsNone(det._hough(gray,0,0,(115,185),
               expected_center=np.array([249.,253.]),
               expected_radius=151.,expected_center_limit_px=12.))


if __name__=='__main__':
    unittest.main()
