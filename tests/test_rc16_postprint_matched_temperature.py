"""RC16 supervised postprint thermally matched VAOC, opt-in only.

Tests simulate actual 220C end-of-print cooldown to 125C and validate
required stability, previous verified camera temperatures, fixed settings,
all six pose readings, timeout, cancellation and native END_PRINT fallback.
No Klipper/hardware action is performed.
"""
import ast
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
import auto_xy_postprint_operator_trial_rc16_thermal_matched as app
from auto_xy_postprint_rc16_supervised import PostPrintSession

def capture(t0=124.7,t1=125.2,label='cycle_02'):
    return {'mode':'PRINT','status':'CALIBRATED_AND_VAOC_EXITED',
        'final_error_mm':[.01465,.00831],
        'measurements':[{
            'label':label,'error_mm':[.01465,.00831],
            'camera_pose_temperature_samples_c':[
                {'pose':p,'tool':tool,
                 'actual_c':[t0,t1],
                 'target_c':[125.,125.]}
                for p,tool in (('t0_start',0),('t1',1),('t0_return',0))
            ]}]}

def final(actual=(124.7,125.2)):
    return {'status':'FINAL_ALIGNMENT_IN_TOLERANCE',
            'final_xy_mm':[.01354,.00938],
            'operator_visible_text':'Real optical proof',
            'postprint_camera_pose_temperature_samples_c':[
                [{'pose':p,'tool':tool,'actual_c':list(actual),
                  'target_c':[125.,125.]}
                 for p,tool in (('t0_start',0),('t1',1),('t0_return',0))]
                for _ in range(2)]}

class FakeLoop:
    def __init__(self):self.now=100.
    def monotonic(self):return self.now
    def pause(self,until):
        self.now=until
        return until

class TestMatchedThermal(unittest.TestCase):
    def setUp(self):
        self.loop=FakeLoop()
        self.commands=[]
        self.x=app.AutoXYPostprintRC16.__new__(app.AutoXYPostprintRC16)
        self.x.reactor=self.loop
        self.x.gcode=SimpleNamespace(run_script_from_command=self.commands.append)
        self.x.max_end_seconds=300.
        self.x._start_report=capture()
        self.x._final_watchdog=lambda:None
        self.x._postprint_heaters_touched=False
        self.mode='fixed'
        def state():
            # At print end nozzles are initially hot, 220/218C.
            # Existing M104 targets cool the nozzles; at t>=106
            # thermistors are 124.7/125.2C and remain steady.
            t=self.loop.now
            return {'extruder':{
                'temperature':220. if t<103 else 158. if t<106 else 124.7,
                'target':125. if self.commands else 0.},
                'extruder1':{
                'temperature':218. if t<103 else 158. if t<106 else 125.2,
                'target':125. if self.commands else 0.}}
        self.states=state
        def check():
            d=state()
            if any(d[k]['temperature']>155.
                   for k in ('extruder','extruder1')):
                raise ValueError('NOZZLE_TOO_HOT_FOR_CAMERA')
            return d
        self.x.gate=SimpleNamespace(
            thermal_band=2.,
            thermal_stable_seconds=5.,
            thermal_wait_seconds=180.,
            camera_temp_pair_tolerance=2.,
            max_camera_nozzle_temp=155.,
            max_camera_target_temp=150.,
            nozzle_states=state,
            check_camera_temps=check,
            selected_thermal_mode=lambda:self.mode,
            selected_thermal_values=lambda mode:[125.,125.])

    def test_real_hot_print_cools_without_unsafe_camera_entry(self):
        proof=self.x._match_preprint_camera_temps(100.)
        self.assertEqual(self.commands,['M104 T0 S125.00','M104 T1 S125.00'])
        self.assertGreaterEqual(self.loop.now,111.)
        self.assertEqual(proof['reference_actual_c'],[124.7,125.2])
        self.assertEqual(proof['target_c'],[125.,125.])
        self.assertTrue(self.x._postprint_heaters_touched)

    def test_actual_owner_97c_and_128c_nozzles_converge_to_125c(self):
        def real_owner_state():
            time_s=self.loop.now
            return {
                'extruder':{'temperature':97.2 if time_s<106 else 124.7,
                            'target':125.},
                'extruder1':{'temperature':127.9 if time_s<106 else 125.2,
                             'target':125.}}
        self.x.gate.nozzle_states=real_owner_state
        self.x.gate.check_camera_temps=real_owner_state
        ready=self.x._match_preprint_camera_temps(100.)
        self.assertGreaterEqual(self.loop.now,111.)
        self.assertEqual(ready['actual_ready_c'],[124.7,125.2])
        self.assertEqual(ready['reference_actual_c'],[124.7,125.2])
        self.assertEqual(self.commands,
                         ['M104 T0 S125.00','M104 T1 S125.00'])

    def test_source_reference_must_be_final_verified_camera_reading(self):
        self.x._start_report=capture()
        self.x._start_report['measurements'][-1]['error_mm']=[.03,.04]
        with self.assertRaisesRegex(app.PostprintRefusal,
                                    'matches XY proof'):
            self.x._match_preprint_camera_temps(100.)
        self.assertEqual(self.commands,[])

    def test_missing_original_thermistors_refuses_without_heating(self):
        self.x._start_report['measurements'][-1].pop(
            'camera_pose_temperature_samples_c')
        with self.assertRaisesRegex(app.PostprintRefusal,
                                    'temperatures unavailable'):
            self.x._match_preprint_camera_temps(100.)
        self.assertEqual(self.commands,[])

    def test_original_camera_poses_drifting_refuse_postprint_comparison(self):
        snapshots=self.x._start_report['measurements'][-1][
            'camera_pose_temperature_samples_c']
        snapshots[0]['actual_c'][0]=118.
        with self.assertRaisesRegex(app.PostprintRefusal,
                                    'preprint camera temperatures were unstable'):
            self.x._match_preprint_camera_temps(100.)
        self.assertEqual(self.commands,[])

    def test_preprint_nozzle_mismatch_rejected(self):
        self.x._start_report=capture(124.,130.)
        with self.assertRaisesRegex(app.PostprintRefusal,
                                    'not mutually matched'):
            self.x._match_preprint_camera_temps(100.)
        self.assertEqual(self.commands,[])

    def test_fixed_mode_uses_existing_configured_camera_targets(self):
        self.x.gate.selected_thermal_values=lambda mode:[124.5,125.5]
        proof=self.x._match_preprint_camera_temps(100.)
        self.assertEqual(proof['target_c'],[124.5,125.5])
        self.assertEqual(self.commands[:2],
                         ['M104 T0 S124.50','M104 T1 S125.50'])

    def test_fixed_mode_does_not_override_different_preprint_actual(self):
        self.x.gate.selected_thermal_values=lambda mode:[110.,110.]
        with self.assertRaisesRegex(app.PostprintRefusal,
                                    'configured fixed'):
            self.x._match_preprint_camera_temps(100.)
        self.assertEqual(self.commands,[])

    def test_nonfixed_mode_uses_actual_verified_reference(self):
        self.mode='ratos'
        proof=self.x._match_preprint_camera_temps(100.)
        self.assertEqual(proof['target_c'],[124.7,125.2])
        self.assertEqual(self.commands[:2],
                         ['M104 T0 S124.70','M104 T1 S125.20'])

    def test_timeout_preserves_protected_failure(self):
        self.x.gate.thermal_wait_seconds=12.
        self.x.gate.nozzle_states=lambda:{
            'extruder':{'temperature':210.,'target':125.},
            'extruder1':{'temperature':210.,'target':125.}}
        with self.assertRaisesRegex(app.PostprintRefusal,'timed out'):
            self.x._match_preprint_camera_temps(100.)
        self.assertEqual(self.commands[:2],
                         ['M104 T0 S125.00','M104 T1 S125.00'])

    def test_unmatched_final_camera_pose_never_qualified(self):
        data=final()
        result=app._verify_matched_camera_thermal_result(
            data,[124.7,125.2],2.)
        self.assertEqual(len(result),6)
        data['postprint_camera_pose_temperature_samples_c'][1][2][
            'actual_c'][0]=118.
        with self.assertRaisesRegex(app.PostprintRefusal,
                                    'changed outside'):
            app._verify_matched_camera_thermal_result(
                data,[124.7,125.2],2.)

    def test_missing_one_final_reading_refuses_without_fabricated_proof(self):
        data=final()
        data['postprint_camera_pose_temperature_samples_c'][0][1][
            'actual_c']=None
        with self.assertRaisesRegex(app.PostprintRefusal,
                                    'Invalid postprint'):
            app._verify_matched_camera_thermal_result(
                data,[124.7,125.2],2.)

    def test_camera_safety_cap_never_overridden_by_hot_reference(self):
        self.x._start_report=capture(152.,152.)
        with self.assertRaisesRegex(app.PostprintRefusal,
                                    'cannot be safely reproduced'):
            self.x._match_preprint_camera_temps(100.)
        self.assertEqual(self.commands,[])

class NativeEndHook(unittest.TestCase):
    def setUp(self):
        x=app.AutoXYPostprintRC16.__new__(app.AutoXYPostprintRC16)
        self.x=x
        x._end_hook_pending=True
        x._end_hook_nonce='a'*64
        x._done=False;x._printing_began=True
        x._cancelled=False;x._owner_off=False
        x._prepared={'nonce':'a'*64,'filename':'__AutoXY_RC16_test.gcode'}
        x._terminal_nonce_verified=False
        x._native_vaoc_active_print_qualified=True
        x._startup_event=None;x._poststart_event=None
        x._in_measure=False;x._start_report=None
        x._start_motor_signature=None;x._start_offsets=None
        x._start_epoch=None;x._last_result=None
        x._postprint_heaters_touched=False
        x._cancel=SimpleNamespace(healthy=lambda:True)
        x._end_hook=SimpleNamespace(healthy=lambda:True)
        x._selected_live=lambda:None
        x._final_watchdog=lambda:None
        x.max_end_seconds=300.
        x.reactor=SimpleNamespace(monotonic=lambda:100.)
        x.session=PostPrintSession()
        x.session.arm_next(printer_idle=True,
            supervised_operator_clearance_ack=True)
        self.original=capture()
        x.gate=SimpleNamespace(
            report=self.original,
            _reuse_motor_callbacks_ready=True,
            _motion_motor_signature=lambda:('motor',),
            offsets=lambda:[.1,.2,.01],
            sts=lambda key:{'is_printing_gcode':False}
            if key=='gcode_macro START_PRINT' else {})
        self.commands=[]
        x.gcode=SimpleNamespace(run_script_from_command=self.commands.append)
        self.messages=[]
        self.cmd=SimpleNamespace(respond_info=self.messages.append)

    def test_native_end_always_turns_off_temporary_hotends_on_failure(self):
        def fail(_start):
            self.x._postprint_heaters_touched=True
            self.commands.append('M104 T0 S125.00')
            raise app.PostprintRefusal('SIMULATED_THERMAL_TIMEOUT')
        self.x._match_preprint_camera_temps=fail
        self.x.cmd_end_hook(self.cmd)
        self.assertEqual(self.x._last_result['status'],'NOT_RUN')
        self.assertIn('SIMULATED_THERMAL_TIMEOUT',self.messages[-1])
        self.assertEqual(self.commands[-1],'TURN_OFF_HEATERS')
        self.assertFalse(self.x._end_hook_pending)
        self.assertEqual(self.x.gate.report,self.original)
        self.assertFalse(self.x.session.status()['next_print_armed'])

    def test_qualified_success_retains_no_offset_writes(self):
        def passed(_start):
            self.x._postprint_heaters_touched=True
            return {'reference_actual_c':[124.7,125.2],
                    'actual_ready_c':[124.7,125.2],
                    'target_c':[125.,125.],
                    'stability_seconds':5.,'band_c':2.}
        self.x._match_preprint_camera_temps=passed
        with patch.object(app,'run_final_only_observation',
                          return_value=final()) as optical:
            self.x.cmd_end_hook(self.cmd)
        optical.assert_called_once()
        self.assertEqual(self.x._last_result['status'],
                         'FINAL_ALIGNMENT_IN_TOLERANCE')
        self.assertTrue(self.x._last_result['thermal_comparison_qualified'])
        self.assertEqual(self.commands,['TURN_OFF_HEATERS'])
        self.assertEqual(self.x.gate.report,self.original)
        self.assertFalse(self.x._end_hook_pending)

    def test_final_optical_temperature_mismatch_refuses_claim(self):
        self.x._match_preprint_camera_temps=lambda t:{
            'reference_actual_c':[124.7,125.2],
            'actual_ready_c':[125.,125.],
            'target_c':[125.,125.],
            'stability_seconds':5.,'band_c':2.}
        result=final()
        result['postprint_camera_pose_temperature_samples_c'][0][0][
            'actual_c']=[114.,125.2]
        with patch.object(app,'run_final_only_observation',
                          return_value=result):
            self.x.cmd_end_hook(self.cmd)
        self.assertEqual(self.x._last_result['status'],'NOT_RUN')
        self.assertIn('changed outside',self.messages[-1])
        self.assertEqual(self.x.gate.report,self.original)

    def test_python39(self):
        self.assertTrue(ast.parse((ROOT/'src/auto_xy_postprint_operator_trial_rc16_thermal_matched.py').read_text(),
                                  feature_version=(3,9)).body)

if __name__=='__main__':unittest.main()
