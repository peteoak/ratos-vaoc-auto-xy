"""Offline end-to-end final-only observation choreography (no printer)."""
import ast
from copy import deepcopy
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from auto_xy_postprint_final_only_coordinator_rc16 import (
    run_final_only_observation)
from test_rc16_postprint_final_only_policy import accepted
from test_rc16_postprint_final_only_report import sample

class FinalOnlyCoordinator(unittest.TestCase):
    def setUp(self):
        self.evidence=accepted()
        self.actions=[]
        self.live_checks=0
        self.watch_checks=0
        self.time=10.
        self.observation=sample()
    def live(self):
        self.live_checks+=1
        return deepcopy(self.evidence)
    def watchdog(self):
        self.watch_checks+=1
        self.actions.append('watchdog')
    def clock(self):return self.time
    def observe(self,guard):
        self.actions.append('native_vaoc_start_simulated')
        guard()
        self.actions.append('camera_read_1_simulated')
        guard()
        self.actions.append('camera_read_2_simulated')
        guard()
        self.actions.append('native_vaoc_end_simulated')
        return deepcopy(self.observation)
    def execute(self,**opts):
        return run_final_only_observation(
            live_evidence=self.live,watchdog=self.watchdog,
            observe=opts.pop('observe',self.observe),
            monotonic=self.clock,report_output=self.actions.append,
            **opts)
    def test_valid_two_frame_reports_final_only_and_original_end(self):
        out=self.execute()
        self.assertEqual(out['status'],'FINAL_ALIGNMENT_IN_TOLERANCE')
        self.assertIsNone(out['drift_since_print_start_mm'])
        self.assertFalse(out['saved_offsets_modified'])
        self.assertTrue(out['native_end_print_must_follow'])
        self.assertGreaterEqual(self.live_checks,7)
        self.assertGreaterEqual(self.watch_checks,7)
        self.assertTrue(any(x=='native_vaoc_end_simulated' for x in self.actions))
        self.assertEqual(self.actions[-1],out)
    def test_missing_file_nonce_cancel_or_owner_ack_prevents_camera_call(self):
        for key,value in [
            ('opted_in',False),('same_protected_file',False),
            ('inline_nonce_verified',False),('sd_active',False),
            ('cancel_requested',True),('clearance_acknowledged',False),
            ('all_motion_motors_enabled',False),
            ('motor_monitor_proven',False)]:
            with self.subTest(key=key):
                self.actions.clear()
                self.evidence=accepted()
                self.evidence[key]=value
                result=self.execute()
                self.assertEqual(result['status'],'NOT_RUN')
                self.assertEqual(self.actions[:-1],['watchdog'])
    def test_home_after_model_start_never_reaches_camera(self):
        self.evidence['motion_event_since_model_start']='homing:home_rails_begin'
        out=self.execute()
        self.assertEqual(out['status'],'NOT_RUN')
        self.assertIn('MODEL_PRINT_MOTOR_OR_HOMING_EVENT',out['reason'])
        self.assertNotIn('native_vaoc_start_simulated',self.actions)
    def test_new_home_or_cancel_between_camera_reads_fails(self):
        def camera(guard):
            guard()
            self.evidence['motion_event_since_model_start']='stepper_enable:motor_off'
            guard()
            self.fail('Unsafe second camera move was authorized')
        out=self.execute(observe=camera)
        self.assertEqual(out['status'],'NOT_RUN')
        self.assertIn('MODEL_PRINT_MOTOR_OR_HOMING_EVENT',out['reason'])
    def test_native_vaoc_exit_unknown_never_reports_pass(self):
        self.observation['native_vaoc_exit_verified']=False
        out=self.execute()
        self.assertEqual(out['status'],'NOT_RUN')
        self.assertIn('NATIVE_VAOC_EXIT_UNVERIFIED',out['reason'])
        self.assertEqual(out['saved_offsets_modified'],
                         'UNVERIFIED_AFTER_FAILURE')
    def test_unknown_native_vaoc_exit_is_reported_as_high_severity(self):
        def failed_observer(guard):
            guard()
            return {'status':'NOT_RUN','reason':'Native macro interrupted',
                    'manual_vaoc_recovery_may_be_required':True,
                    'native_vaoc_exit_verified':False}
        out=self.execute(observe=failed_observer)
        self.assertEqual(out['status'],'NOT_RUN')
        self.assertTrue(out['manual_vaoc_recovery_may_be_required'])
        self.assertFalse(out['native_vaoc_exit_verified'])
        self.assertIn('SUPERVISED RECOVERY REQUIRED',out['reason'])

    def test_late_file_swap_after_two_frames_cannot_pass(self):
        def camera(guard):
            res=self.observe(guard)
            self.evidence['same_protected_file']=False
            return res
        out=self.execute(observe=camera)
        self.assertEqual(out['status'],'NOT_RUN')
        self.assertIn('PROTECTED_FILE_IDENTITY_LOST',out['reason'])
    def test_timeout_and_nan_budget_fail(self):
        self.time=10.
        def camera(guard):
            self.time=330.
            guard()
        out=self.execute(observe=camera)
        self.assertEqual(out['status'],'NOT_RUN')
        self.assertIn('time budget',out['reason'])
        for seconds in (float('nan'),float('inf'),-1.,301.,29.):
            with self.subTest(seconds=seconds):
                with self.assertRaises(ValueError):
                    self.execute(budget_seconds=seconds)
    def test_bad_camera_evidence_cannot_announce_success(self):
        self.observation['camera_capture_evidence'][1]['t1_sha256']='a'*64
        out=self.execute()
        self.assertEqual(out['status'],'NOT_RUN')
        self.assertIn('REUSED_CAMERA_IMAGE',out['reason'])
        self.assertIsNone(out['drift_since_print_start_mm'])
    def test_optional_report_failure_does_not_own_native_end(self):
        r=run_final_only_observation(
            live_evidence=self.live,watchdog=self.watchdog,
            observe=self.observe,monotonic=self.clock,
            report_output=lambda result:1/0)
        self.assertEqual(r['status'],'FINAL_ALIGNMENT_IN_TOLERANCE')
        self.assertTrue(r['native_end_print_must_follow'])
    def test_python39_and_no_motion_or_end_commands(self):
        s=(ROOT/'src/auto_xy_postprint_final_only_coordinator_rc16.py').read_text()
        self.assertTrue(ast.parse(s,feature_version=(3,9)).body)
        for command in ("run_script_from_command(","register_command(",
                        "SAVE_VARIABLE","M24","M84"):
            self.assertNotIn(command,s)
if __name__=='__main__':unittest.main()
