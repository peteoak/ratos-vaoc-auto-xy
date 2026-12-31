"""Offline final-only native VAOC camera adapter tests.

Everything uses disposable temporary paths and a fake Klipper gate; nothing
opens a camera, changes printer offsets, runs G-code or communicates with PI.
"""
import ast
import importlib
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
import unittest
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from auto_xy_postprint_final_only_camera_rc16 import (
    read_verified_final_context,
    execute_final_only_postprint_measurements,
    PostPrintCameraRefused)

class FakeGate:
    def __init__(self,root):
        self.results=root
        self.report={
            'mode':'PRINT','status':'CALIBRATED_AND_VAOC_EXITED',
            'final_error_mm':[0.003,-0.002],
            'camera_transform':[[300.,0.],[0.,300.]],
            'final_offsets':[0.13,-0.21,0.01],
            'started_at':10}
        self.directory='/private/preprint'
        self.phase='FINISHING'
        self.busy=False
        self.protected_print_enabled=True
        self.active=0
        self.delta=[0.,0.]
        self.count=0
        self.deadline=1000000.
        self.temp_guard_active=False
        self.base=[0.,0.,0.]
        self._vision_session_invalid=True  # Old camera epoch invalidated.
        # Production RC15 dev6 controller has neither experimental field.
        self._protected_session={
            'phase':'FINISHING','invalid':False,
            'filename':'__AutoXY_RC16_abcd.gcode',
            'motor_signature':('OLD_PREPRINT_MOTOR_PROOF',)}
        self._commission_data={'camera_id':'fixed'}
        self._motor_signature=('stepper_x','stepper_y','stepper_z')
        self.positions={'homed_axes':'xyz'}
        self.native_vaoc=False
        self.print_stats={'state':'printing',
                          'filename':'__AutoXY_RC16_abcd.gcode'}
        self._offsets=[0.13,-0.21,0.01]
        self.reactor=SimpleNamespace(monotonic=lambda:50.)
        self.printer=SimpleNamespace(get_state_message=lambda:('x','ready'))
        self.actions=[]
        self.ensure_ok=lambda: (_ for _ in ()).throw(
            ValueError('Stale preprint reference invalidated'))
        self.measure_count=0
    def enabled(self):return True
    def offsets(self):return list(self._offsets)
    def flag(self,key):return False
    def sts(self,name):
        if name=='gcode_macro _VAOC':return {'is_started':self.native_vaoc}
        if name=='toolhead':return self.positions
        if name=='print_stats':return self.print_stats
        if name in ('extruder','extruder1'):
            return {'temperature':45.,'target':0.}
        return {}
    def virtual_sd_active(self):return True
    def _motion_motor_signature(self):return self._motor_signature
    def check_camera_temps(self):return None
    def save_report(self):return None
    def save_report_best_effort(self):return None
    def _stop_vision_process(self):return None
    def run_gcode(self,value):
        self.actions.append(value)
        if value=='_VAOC_START':self.native_vaoc=True
        if value=='_VAOC_END':self.native_vaoc=False
    def cp(self):return [0.,0.,0.]
    def verify_pose(self):return None
    def select(self,tool):
        self.ensure_ok()
        self.active=tool
    def measure(self,matrix,label):
        self.ensure_ok()
        self.measure_count+=1
        return [0.007+self.measure_count*.001,-0.006]
    def move(self,axis,value):self.ensure_ok()

class FinalOnlyCamera(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.gate=FakeGate(Path(self.tmp.name))
        self.guard_calls=0
        self.recent_event=None
    def guard(self):
        self.guard_calls+=1
        if self.recent_event is not None:
            raise PostPrintCameraRefused(self.recent_event)
    def test_old_camera_motor_epoch_is_not_a_drift_baseline(self):
        r=read_verified_final_context(self.gate,self.guard)
        self.assertEqual(r['camera_transform'],[[300.,0.],[0.,300.]])
        self.assertFalse(r['preprint_baseline_comparable'])
        self.assertNotIn('start_error_mm',r)
        self.assertTrue(self.gate._vision_session_invalid)

    def test_current_homed_axes_and_motor_monitor_required(self):
        self.gate.positions['homed_axes']='xy'
        with self.assertRaisesRegex(PostPrintCameraRefused,'XYZ homing'):
            read_verified_final_context(self.gate,self.guard)
        self.gate.positions['homed_axes']='xyz'
        self.gate._motor_signature=None
        with self.assertRaisesRegex(PostPrintCameraRefused,'motion stepper'):
            read_verified_final_context(self.gate,self.guard)

    def test_native_active_and_offset_changes_block_before_movement(self):
        self.gate.native_vaoc=True
        with self.assertRaisesRegex(PostPrintCameraRefused,'already active'):
            read_verified_final_context(self.gate,self.guard)
        self.gate.native_vaoc=False
        self.gate._offsets[0]+=.05
        with self.assertRaisesRegex(PostPrintCameraRefused,'offsets changed'):
            read_verified_final_context(self.gate,self.guard)

    def test_two_current_camera_observations_native_entry_exit_and_no_offsets(self):
        fake_evidence=[
            {'t0_sha256':'a'*64,'t1_sha256':'b'*64,
             'completed_monotonic_s':1.},
            {'t0_sha256':'c'*64,'t1_sha256':'d'*64,
             'completed_monotonic_s':2.},
        ]
        with patch('auto_xy_postprint_final_only_camera_rc16._collect_captures',
                   return_value=(fake_evidence, ['camera_image']*12)):
            result=execute_final_only_postprint_measurements(
                self.gate,None,self.guard,max_seconds=90.)
        self.assertEqual(result['status'],'OBSERVED_FINAL_ONLY')
        self.assertFalse(hasattr(self.gate,'_motion_x_zero'))
        self.assertFalse(hasattr(self.gate,'_scale_axis_baselines'))
        self.assertEqual(self.gate.actions,[' _NONE_'] if False else
                         ['_VAOC_START','_VAOC_END'])
        self.assertFalse(self.gate.native_vaoc)
        self.assertEqual(self.gate.measure_count,2)
        self.assertEqual(result['measurement_type'],'ABSOLUTE_FINAL_NOZZLE_XY')
        self.assertIsNone(result['drift_since_print_start_mm'])
        self.assertEqual(result['offsets_modified'],False)
        self.assertEqual(self.gate.offsets(),[0.13,-0.21,0.01])
        self.assertTrue(self.gate._vision_session_invalid)
        self.assertGreater(self.guard_calls,5)

    def test_cancel_when_camera_active_may_exit_only_if_pose_trusted(self):
        def guarded():
            self.guard_calls+=1
            if self.gate.native_vaoc:
                raise PostPrintCameraRefused('CANCEL_REQUESTED')
        result=execute_final_only_postprint_measurements(
            self.gate,None,guarded,max_seconds=90.)
        self.assertEqual(result['status'],'NOT_RUN')
        self.assertIn('CANCEL_REQUESTED',result['reason'])
        self.assertNotIn('_VAOC_END',self.gate.actions)
        self.assertTrue(result['manual_vaoc_recovery_may_be_required'])
        self.assertEqual(self.gate.offsets(),[0.13,-0.21,0.01])
        self.assertTrue(self.gate._vision_session_invalid)

    def test_new_motor_disable_during_camera_refuses_further_moves(self):
        def changing_measure(m,label):
            self.gate.ensure_ok()
            self.gate._motor_signature=None
            self.gate.ensure_ok()
        self.gate.measure=changing_measure
        result=execute_final_only_postprint_measurements(
            self.gate,None,self.guard,max_seconds=90.)
        self.assertEqual(result['status'],'NOT_RUN')
        self.assertIn('Motion steppers changed',result['reason'])
        self.assertEqual(self.gate.offsets(),[0.13,-0.21,0.01])

    def test_wrong_original_protected_file_never_starts_vaoc(self):
        self.gate.print_stats['filename']='another.gcode'
        with self.assertRaisesRegex(PostPrintCameraRefused,'Original protected'):
            read_verified_final_context(self.gate,self.guard)
        self.assertFalse(self.gate.actions)

    def test_gate_attr_contract_matches_authoritative_controller(self):
        source=(ROOT/'src/auto_xy_gate.py').read_text()
        from auto_xy_postprint_final_only_camera_rc16 import REQUIRED_GATE_ATTRS
        self.assertNotIn('_motion_x_zero',REQUIRED_GATE_ATTRS)
        self.assertNotIn('_scale_axis_baselines',REQUIRED_GATE_ATTRS)
        for field in REQUIRED_GATE_ATTRS:
            self.assertIn(field,source)
        self.assertFalse(hasattr(self.gate,'_motion_x_zero'))
        self.assertFalse(hasattr(self.gate,'_scale_axis_baselines'))

    def test_state_restored_after_success_without_inventing_attrs(self):
        before=(self.gate.report,self.gate.directory,self.gate.phase,
                self.gate.ensure_ok)
        fake_evidence=[
            {'t0_sha256':'a'*64,'t1_sha256':'b'*64,
             'completed_monotonic_s':1.},
            {'t0_sha256':'c'*64,'t1_sha256':'d'*64,
             'completed_monotonic_s':2.},
        ]
        with patch('auto_xy_postprint_final_only_camera_rc16._collect_captures',
                   return_value=(fake_evidence,['camera_image']*12)):
            result=execute_final_only_postprint_measurements(
                self.gate,None,self.guard,max_seconds=90.)
        self.assertEqual(result['status'],'OBSERVED_FINAL_ONLY')
        self.assertEqual(self.gate.report,before[0])
        self.assertEqual(self.gate.directory,before[1])
        self.assertEqual(self.gate.phase,before[2])
        self.assertIs(self.gate.ensure_ok,before[3])
        self.assertFalse(hasattr(self.gate,'_motion_x_zero'))
        self.assertFalse(hasattr(self.gate,'_scale_axis_baselines'))

    def test_python39_and_no_offset_write_commands(self):
        data=(ROOT/'src/auto_xy_postprint_final_only_camera_rc16.py').read_text()
        self.assertTrue(ast.parse(data,feature_version=(3,9)).body)
        self.assertNotIn('_VAOC_SET_TOOL',data)
        self.assertNotIn('SAVE_VARIABLE',data)

if __name__=='__main__':
    unittest.main()
