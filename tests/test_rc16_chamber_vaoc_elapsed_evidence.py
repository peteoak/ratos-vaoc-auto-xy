"""RC16 chamber air temp and elapsed between pre/post VAOC camera reads.

Tests use mock Klipper sensor status. Never change heater target, print G-code,
camera motion, correction, or the authenticated print's saved offsets.
"""
import ast
import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import copy
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from auto_xy_postprint_operator_trial_rc16 import (
    attach_prepost_xy_comparison,_append_chamber_vaoc_elapsed_evidence)

def poses(t1_monotonic,chamber,sensor='temperature_sensor chamber'):
    return [
        {'pose':pose,'tool':tool,'camera_pose_monotonic_s':t1_monotonic+delta,
         'chamber_sensor':sensor,'chamber_actual_c':chamber,
         'actual_c':[121.,123.],'target_c':[125.,125.]}
        for pose,tool,delta in [('t0_start',0,-2.),('t1',1,0.),
                               ('t0_return',0,2.)]
    ]

def before():
    return {'mode':'PRINT','status':'CALIBRATED_AND_VAOC_EXITED',
            'final_error_mm':[.007,.004],
            'measurements':[{'label':'cycle_01','error_mm':[.012,.006],
                             'camera_pose_temperature_samples_c':poses(100.,40.)},
                            {'label':'cycle_02','error_mm':[.007,.004],
                             'camera_pose_temperature_samples_c':poses(1050.,42.)}]}

def after():
    return {'status':'FINAL_ALIGNMENT_IN_TOLERANCE',
            'final_xy_mm':[.011,.006],
            'operator_visible_text':(
                'AutoXY postprint FINAL_ALIGNMENT_IN_TOLERANCE\n'
                'Normal RatOS END_PRINT follows.'),
            'postprint_camera_pose_temperature_samples_c':[
                poses(1050.+2*3600+75.,46.),
                poses(1050.+2*3600+95.,48.),
            ]}

class ChamberTime(unittest.TestCase):
    def test_before_after_chamber_and_time_with_average(self):
        result=attach_prepost_xy_comparison(
            after(),before(),reference_epoch_verified=False)
        c=result['vaoc_chamber_time_evidence']
        self.assertEqual(c['time_reference'],
                         'LAST_VERIFIED_PREPRINT_T1_TO_FIRST_POSTPRINT_T1')
        self.assertEqual(c['elapsed_pre_to_first_post_camera_s'],7275.)
        self.assertEqual(c['postprint_two_camera_readings_spread_s'],20.)
        self.assertTrue(c['chamber_data_available'])
        self.assertEqual(c['chamber_sensor'],'temperature_sensor chamber')
        self.assertEqual(c['preprint_chamber_actual_c'],42.)
        self.assertEqual(c['postprint_chamber_actual_c'],47.)
        self.assertEqual(c['chamber_change_c'],5.)
        self.assertIn('2h 1m 15s',result['operator_visible_text'])
        self.assertIn('BEFORE 42.0 C; AFTER 47.0 C; change +5.0 C',
                      result['operator_visible_text'])
        self.assertEqual(result['final_xy_mm'],[.011,.006])
        self.assertIsNone(result['drift_since_print_start_mm'])

    def test_temperature_not_stabilized_is_explicit(self):
        report=attach_prepost_xy_comparison(
            after(),before(),reference_epoch_verified=True)
        self.assertIn('not temperature-stabilised',report['operator_visible_text'])
        self.assertEqual(report['status'],'FINAL_ALIGNMENT_IN_TOLERANCE')

    def test_missing_chamber_sensor_does_not_erase_elapsed(self):
        end=after()
        for group in end['postprint_camera_pose_temperature_samples_c']:
            for item in group:
                item['chamber_sensor']=None
                item['chamber_actual_c']=None
        result=attach_prepost_xy_comparison(end,before(),
                                            reference_epoch_verified=False)
        evidence=result['vaoc_chamber_time_evidence']
        self.assertFalse(evidence['chamber_data_available'])
        self.assertEqual(evidence['elapsed_pre_to_first_post_camera_s'],7275.)
        self.assertIsNone(evidence['chamber_change_c'])
        self.assertIn('unavailable',result['operator_visible_text'])

    def test_mixed_sensor_names_do_not_corrupt_chamber_delta(self):
        end=after()
        for group in end['postprint_camera_pose_temperature_samples_c']:
            for item in group:item['chamber_sensor']='temperature_sensor chamber_temp'
        r=attach_prepost_xy_comparison(end,before(),
                                       reference_epoch_verified=False)
        self.assertFalse(r['vaoc_chamber_time_evidence']['chamber_data_available'])

    def test_invalid_time_cannot_be_presented_as_elapsed(self):
        for kind in ('rewind','no_sample','too_long','inf','post_reverse'):
            start=before();end=after()
            group=end['postprint_camera_pose_temperature_samples_c']
            if kind=='rewind':group[0][1]['camera_pose_monotonic_s']=1049.
            elif kind=='no_sample':del start['measurements'][1][
                'camera_pose_temperature_samples_c'][1]['camera_pose_monotonic_s']
            elif kind=='too_long':group[0][1]['camera_pose_monotonic_s']=\
                1050.+33*86400
            elif kind=='inf':group[0][1]['camera_pose_monotonic_s']=float('inf')
            elif kind=='post_reverse':group[1][1]['camera_pose_monotonic_s']=\
                group[0][1]['camera_pose_monotonic_s']-5
            r=attach_prepost_xy_comparison(end,start,
                                            reference_epoch_verified=False)
            with self.subTest(kind=kind):
                self.assertNotIn('vaoc_chamber_time_evidence',r)
                self.assertEqual(r['status'],'FINAL_ALIGNMENT_IN_TOLERANCE')

    def test_last_verified_measurement_selected_not_earlier(self):
        pre=before()
        pre['measurements'].append({'label':'bad_future',
            'error_mm':[.008,.004],
            'camera_pose_temperature_samples_c':poses(1500.,70.)})
        r=attach_prepost_xy_comparison(
            after(),pre,reference_epoch_verified=False)
        self.assertEqual(r['vaoc_chamber_time_evidence'][
            'preprint_chamber_actual_c'],42.)

    def test_no_thermal_record_or_invalid_chamber_only_affects_evidence(self):
        pre=before()
        pre['measurements'][1].pop('camera_pose_temperature_samples_c')
        r=attach_prepost_xy_comparison(after(),pre,
                                       reference_epoch_verified=True)
        self.assertNotIn('vaoc_chamber_time_evidence',r)
        self.assertEqual(r['status'],'FINAL_ALIGNMENT_IN_TOLERANCE')

class ChamberSensorSampling(unittest.TestCase):
    def _gate(self,module,sensors):
        g=module.AutoXYGate.__new__(module.AutoXYGate)
        class Sensor:
            def __init__(self,value):self.value=value
            def get_status(self,when):return {'temperature':self.value}
        g.printer=SimpleNamespace(lookup_object=lambda key,default=None:(
            Sensor(sensors[key]) if key in sensors else default))
        g.reactor=SimpleNamespace(monotonic=lambda:100.)
        return g
    def test_ratos_canonical_chamber_air_sensor_prioritized(self):
        for name in ('auto_xy_gate_rc16_chamber_elapsed_evidence.py',
                     'auto_xy_gate_rc16_recovery_chamber_elapsed_evidence.py'):
            module_name='temp_chamber_'+name.replace('.py','')
            spec=importlib.util.spec_from_file_location(module_name,ROOT/'src'/name)
            m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
            g=self._gate(m,{
                'temperature_sensor chamber':43.5,
                'temperature_sensor chamber_temp':48.1,
                'heater_generic chamber_heater':250.})
            self.assertEqual(g.chamber_sensor_snapshot(),{
                'sensor':'temperature_sensor chamber','actual_c':43.5})
            self.assertTrue(ast.parse((ROOT/'src'/name).read_text(),
                                      feature_version=(3,9)).body)
    def test_measure_records_chamber_and_time_at_each_existing_camera_pose(self):
        for name in ('auto_xy_gate_rc16_chamber_elapsed_evidence.py',
                     'auto_xy_gate_rc16_recovery_chamber_elapsed_evidence.py'):
            with self.subTest(name=name):
                spec=importlib.util.spec_from_file_location(
                    'chamber_pose_measure',ROOT/'src'/name)
                mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
                gate=self._gate(mod,{'temperature_sensor chamber':41.5})
                gate.camera_diagnostics_enabled=False
                gate.tol=.030
                gate.select=lambda tool:None
                centers=iter([[640.,480.],[642.,481.],[640.,480.]])
                gate.reference=lambda label:(next(centers),0.)
                gate.nozzle_states=lambda:{
                    'extruder':{'temperature':124.7,'target':125.},
                    'extruder1':{'temperature':125.2,'target':125.}}
                gate.sts=lambda sensor:(
                    {'temperature':55.,'target':55.}
                    if sensor=='heater_bed' else {})
                gate.offsets=lambda:[0.,0.,0.]
                events=[]
                gate.record=lambda kind,**payload:events.append((kind,payload))
                result=gate.measure([[300.,0.],[0.,300.]],'cycle_02')
                self.assertAlmostEqual(result[0],2./300.,places=5)
                self.assertEqual(len(events),1)
                poses=events[0][1]['camera_pose_temperature_samples_c']
                self.assertEqual([x['pose'] for x in poses],
                                 ['t0_start','t1','t0_return'])
                self.assertEqual([x['chamber_actual_c'] for x in poses],
                                 [41.5]*3)
                self.assertEqual([x['chamber_sensor'] for x in poses],
                                 ['temperature_sensor chamber']*3)
                stamps=[x['camera_pose_monotonic_s'] for x in poses]
                self.assertTrue(all(isinstance(x,float) and x>0
                                    for x in stamps))
                self.assertTrue(stamps[0]<=stamps[1]<=stamps[2])
                self.assertEqual(poses[1]['actual_c'],[124.7,125.2])

    def test_measure_missing_air_sensor_does_not_block_optical_check(self):
        spec=importlib.util.spec_from_file_location(
            'missing_chamber_measure',
            ROOT/'src/auto_xy_gate_rc16_chamber_elapsed_evidence.py')
        mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
        gate=self._gate(mod,{'heater_generic chamber_heater':180.})
        gate.camera_diagnostics_enabled=False;gate.tol=.030
        gate.select=lambda tool:None
        centers=iter([[640.,480.],[642.,481.],[640.,480.]])
        gate.reference=lambda label:(next(centers),0.)
        gate.nozzle_states=lambda:{
            'extruder':{'temperature':125.,'target':125.},
            'extruder1':{'temperature':125.,'target':125.}}
        gate.sts=lambda sensor:{'temperature':55.,'target':55.}
        gate.offsets=lambda:[0.,0.,0.]
        events=[]
        gate.record=lambda kind,**payload:events.append(payload)
        xy=gate.measure([[300.,0.],[0.,300.]],'cycle_02')
        self.assertAlmostEqual(xy[0],2./300.,places=5)
        records=events[0]['camera_pose_temperature_samples_c']
        self.assertTrue(all(row['chamber_actual_c'] is None
                            for row in records))
        self.assertTrue(all(row['camera_pose_monotonic_s']>0
                            for row in records))

    def test_no_configured_air_sensor_reports_missing_not_heater_element(self):
        spec=importlib.util.spec_from_file_location(
            'chamber_missing',ROOT/'src/auto_xy_gate_rc16_chamber_elapsed_evidence.py')
        m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
        g=self._gate(m,{'heater_generic chamber_heater':150.})
        self.assertEqual(g.chamber_sensor_snapshot(),{
            'sensor':None,'actual_c':None})

if __name__=='__main__':
    unittest.main()
