"""Measured pre/post hotend temperatures at actual optical camera poses.

Pure mocked gate and already accepted postprint image data. No hardware access.
"""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import ast
import unittest
ROOT=Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0,str(ROOT/'src'))
from auto_xy_postprint_operator_trial_rc16 import attach_prepost_xy_comparison
from auto_xy_postprint_final_only_report_rc16 import final_only_report

def samples(t0,t1):
    # Temps are ACTUAL at each imaging pose, while targets may differ.
    return [
        {'pose':pose,'tool':tool,
         'actual_c':[t0,t1],'target_c':[0.,0.],
         'bed_actual_c':55.,'bed_target_c':55.}
        for pose,tool in [('t0_start',0),('t1',1),('t0_return',0)]
    ]

def preprint_report():
    return {
        'mode':'PRINT','status':'CALIBRATED_AND_VAOC_EXITED',
        'final_error_mm':[.006,-.004],
        'measurements':[{
            'label':'verify_last','error_mm':[.006,-.004],
            'camera_pose_temperature_samples_c':samples(118.,121.)}],
    }

def final_report():
    return {
        'status':'FINAL_ALIGNMENT_IN_TOLERANCE',
        'final_xy_mm':[.011,.008],
        'operator_visible_text':'AutoXY postprint FINAL_ALIGNMENT_IN_TOLERANCE\n'
                                'Normal RatOS END_PRINT follows.',
        'postprint_camera_pose_temperature_samples_c':[
            samples(100.,103.),samples(96.,99.)],
    }

class TemperatureReporting(unittest.TestCase):
    def test_actual_sensor_temps_reported_with_prepost_and_delta(self):
        r=attach_prepost_xy_comparison(
            final_report(),preprint_report(),reference_epoch_verified=False)
        t=r['nozzle_camera_temperatures_c']
        self.assertEqual(t['preprint_actual_c'],[118.,121.])
        self.assertEqual(t['postprint_actual_c'],[98.,101.])
        self.assertEqual(t['actual_change_c'],[-20.,-20.])
        self.assertEqual(t['sampling'],'SENSOR_AT_T1_CAMERA_POSE')
        self.assertFalse(t['matched_temperature_confirmed'])
        self.assertIn('BEFORE T0 118.0 C T1 121.0 C',r['operator_visible_text'])
        self.assertIn('AFTER T0 98.0 C T1 101.0 C',r['operator_visible_text'])
        self.assertIn('change T0 -20.0 C T1 -20.0 C',r['operator_visible_text'])
        self.assertIn('Postprint heaters OFF',r['operator_visible_text'])
        self.assertEqual(r['final_xy_mm'],[.011,.008])
        self.assertIsNone(r['drift_since_print_start_mm'])

    def test_mismatch_with_prior_calibration_never_substitutes_wrong_temp(self):
        p=preprint_report()
        p['measurements'].append({
            'label':'unrelated','error_mm':[.021,-.004],
            'camera_pose_temperature_samples_c':samples(234.,234.)})
        r=attach_prepost_xy_comparison(
            final_report(),p,reference_epoch_verified=True)
        self.assertEqual(r['nozzle_camera_temperatures_c']['preprint_actual_c'],
                         [118.,121.])
        self.assertAlmostEqual(r['drift_since_print_start_mm'][0],.005)
        self.assertAlmostEqual(r['drift_since_print_start_mm'][1],.012)

    def test_missing_preprint_or_postprint_sensor_telemetry_keeps_xy_status(self):
        for kind in ('pre_missing','post_missing','nan','wrong_number','bad_label'):
            p=preprint_report();end=final_report()
            if kind=='pre_missing':
                del p['measurements'][0]['camera_pose_temperature_samples_c']
            elif kind=='post_missing':
                del end['postprint_camera_pose_temperature_samples_c']
            elif kind=='nan':
                p['measurements'][0]['camera_pose_temperature_samples_c'][1][
                    'actual_c'][0]=float('nan')
            elif kind=='wrong_number':
                end['postprint_camera_pose_temperature_samples_c'][1][1][
                    'actual_c']=[33.]
            elif kind=='bad_label':
                end['postprint_camera_pose_temperature_samples_c'][0][1][
                    'pose']='wrong'
            r=attach_prepost_xy_comparison(
                end,p,reference_epoch_verified=False)
            with self.subTest(kind=kind):
                self.assertNotIn('nozzle_camera_temperatures_c',r)
                self.assertEqual(r['status'],'FINAL_ALIGNMENT_IN_TOLERANCE')
                self.assertEqual(r['final_xy_mm'],[.011,.008])
                self.assertNotIn('Nozzle sensor temperatures',r['operator_visible_text'])

    def test_prepost_equal_is_explicitly_true_when_sensor_readings_match(self):
        f=final_report()
        f['postprint_camera_pose_temperature_samples_c']=[
            samples(118.,121.),samples(118.,121.)]
        result=attach_prepost_xy_comparison(f,preprint_report(),
                                            reference_epoch_verified=True)
        self.assertTrue(result['nozzle_camera_temperatures_c'][
            'matched_temperature_confirmed'])
        self.assertEqual(result['nozzle_camera_temperatures_c'][
            'actual_change_c'],[0.,0.])

class GateCameraPoseSampling(unittest.TestCase):
    def test_both_controller_variants_record_actual_at_each_pose(self):
        for name in ('auto_xy_gate_rc16_temperature_evidence.py',
                     'auto_xy_gate_rc16_recovery_temperature_evidence.py'):
            with self.subTest(name=name):
                spec=importlib.util.spec_from_file_location(
                    'gate_temperature_test',ROOT/'src'/name)
                module=importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                g=module.AutoXYGate.__new__(module.AutoXYGate)
                actions=[];stored=[]
                g.camera_diagnostics_enabled=False
                g.tol=.03
                g.select=lambda tool:actions.append(('select',tool))
                coords=iter([[100.,100.],[101.,101.],[100.,100.]])
                g.reference=lambda label:(next(coords),0.)
                def states():
                    pose=len([x for x in actions if x[0]=='select'])
                    return {
                        'extruder':{'temperature':110+pose,'target':115},
                        'extruder1':{'temperature':120+pose,'target':125}}
                g.nozzle_states=states
                g.sts=lambda name:{'temperature':55.,'target':55.}
                g.offsets=lambda:[0.,0.,0.]
                g.record=lambda kind,**kwargs:stored.append((kind,kwargs))
                matrix=[[300.,0.],[0.,300.]]
                returned=g.measure(matrix,'verify_last')
                self.assertLess(abs(returned[0]),.02)
                self.assertEqual(len(stored),1)
                row=stored[0][1]
                snapshots=row['camera_pose_temperature_samples_c']
                self.assertEqual([x['pose'] for x in snapshots],
                                 ['t0_start','t1','t0_return'])
                self.assertEqual(snapshots[1]['actual_c'],[112.,122.])
                self.assertEqual(snapshots[1]['target_c'],[115.,125.])
                self.assertEqual(snapshots[1]['bed_actual_c'],55.)
                self.assertEqual(actions,[('select',0),('select',1),('select',0)])
                self.assertTrue(ast.parse((ROOT/'src'/name).read_text(),
                                          feature_version=(3,9)).body)

    def test_missing_thermistor_snapshot_never_refuses_good_camera(self):
        spec=importlib.util.spec_from_file_location(
            'gate_temperature_test',
            ROOT/'src/auto_xy_gate_rc16_temperature_evidence.py')
        module=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        g=module.AutoXYGate.__new__(module.AutoXYGate)
        g.camera_diagnostics_enabled=False;g.tol=.03
        g.select=lambda tool:None
        centres=iter([[100.,100.],[101.,101.],[100.,100.]])
        g.reference=lambda label:(next(centres),0.)
        g.nozzle_states=lambda:(_ for _ in ()).throw(KeyError('sensor offline'))
        g.sts=lambda name:{'temperature':55.,'target':55.}
        g.offsets=lambda:[0.,0.,0.]
        reports=[]
        g.record=lambda kind,**kwargs:reports.append(kwargs)
        result=g.measure([[300.,0.],[0.,300.]],'verify_last')
        self.assertAlmostEqual(result[0],1/300)
        self.assertIsNone(reports[0]['camera_pose_temperature_samples_c'][0][
            'actual_c'])

if __name__=='__main__':unittest.main()
