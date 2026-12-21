"""Offline RC16 post-print XY diagnostics safety-contract tests.

No Klipper, camera, stepper or active print interactions. No source data.
"""
import importlib.util
import copy
from pathlib import Path
import unittest
from unittest.mock import patch

PATH=Path(__file__).resolve().parents[1]/'src/auto_xy_postprint_rc16_lab.py'
spec=importlib.util.spec_from_file_location('postprint_lab',PATH)
post=importlib.util.module_from_spec(spec)
spec.loader.exec_module(post)

FILE="a"*64
OTHER="b"*64
SAFE_TRAVEL={"safe_path_qualified":True,"part_height_known":True,
             "clearance_physically_verified":True}
TEMP={"bed":80.,"t0":150.,"t1":150.}


class PostprintOptInTests(unittest.TestCase):
    def setUp(self):
        self.s=post.PostPrintSession()
        self.start=dict(file_sha256=FILE,mode='INDEPENDENT',toolshifts=15,
                        print_start_verified=True,baseline_xy_mm=[.006,-.008],
                        source='protected_virtual_sd',initial_offsets=[-.127,-.249],
                        homing_epoch='fresh_home_001',initial_temperature=TEMP)
        self.end=dict(file_sha256=FILE,status='printing',sd_active=True,
                      motors_enabled=True,homing_epoch='fresh_home_001',
                      current_offsets=[-.127,-.249],vaoc_active=False,
                      autoxy_fault=False,travel_clearance_receipt=SAFE_TRAVEL,
                      camera_temperature_safe=True,camera_identity_verified=True)

    def arm(self):
        self.s.arm_next(printer_idle=True)
        return self.s.begin(**self.start)

    def marker(self,nonce=None):
        token=nonce or self.s._active['marker_nonce']
        self.s.witness_final_marker(nonce=token,file_sha256=FILE,
                                    from_trusted_processed_file=True)

    def preflight(self,**updates):
        kwargs=dict(self.end)
        kwargs.update(updates)
        kwargs.pop('captured_readings',None)
        kwargs.pop('measurement_latency_s',None)
        return self.s.preflight_end(**kwargs)

    def finish(self,readings=None,**updates):
        frames=[
            {"t0_sha256":"1"*64,"t1_sha256":"2"*64,
             "completed_monotonic_s":100.0},
            {"t0_sha256":"3"*64,"t1_sha256":"4"*64,
             "completed_monotonic_s":101.5}]
        args=dict(self.end,captured_readings=readings or [[.011,-.009],[.012,-.010]],
                  camera_capture_evidence=frames)
        args.update(updates)
        return self.s.finish(**args)

    def test_default_off_and_no_stale_print_state(self):
        self.assertEqual(self.s.status()['next_print_armed'],False)
        self.assertEqual(self.s.begin(**self.start)['result'],'NOT_ARMED')
        self.assertIsNone(self.s.finish(**dict(self.end,captured_readings=[[0,0],[0,0]])))

    def test_user_arm_is_next_print_only(self):
        self.assertEqual(self.arm()['result'],'BOUND_TO_NEXT_PRINT')
        self.assertFalse(self.s.status()['next_print_armed'])
        self.assertTrue(self.s.status()['active'])
        self.assertIsNone(self.s._last)

    def test_arm_requires_idle_and_no_held_recovery(self):
        with self.assertRaises(post.PostPrintRefused):
            self.s.arm_next(printer_idle=False)
        with self.assertRaises(post.PostPrintRefused):
            self.s.arm_next(printer_idle=True,protected_recovery_pending=True)

    def test_off_clears_next_without_disabling_ongoing_diagnostic(self):
        self.s.arm_next(printer_idle=True)
        self.assertFalse(self.s.off()['next_print_armed'])
        self.assertFalse(self.s.begin(**self.start)['armed'])
        self.arm()
        self.assertTrue(self.s.off()['active_print_unchanged'])
        self.assertTrue(self.s.status()['active'])

    def test_single_tool_copy_mirror_consume_arm_without_measurement(self):
        for mode,count in [('SINGLE_TOOL',0),('COPY',16),('MIRROR',14),('INDEPENDENT',0)]:
            session=post.PostPrintSession()
            session.arm_next(printer_idle=True)
            data=dict(self.start,mode=mode,toolshifts=count)
            self.assertFalse(session.begin(**data)['armed'])
            self.assertFalse(session.status()['active'])
            self.assertEqual(session.status()['last_result'],'SKIPPED')
            self.assertFalse(session._last['print_already_manufactured'])
            self.assertFalse(session.status()['next_print_armed'])

    def test_unverified_start_must_not_get_rerun_from_old_calibration(self):
        self.s.arm_next(printer_idle=True)
        data=dict(self.start,print_start_verified=False)
        self.assertEqual(self.s.begin(**data)['result'],'SKIPPED_UNVERIFIED_START')
        self.assertEqual(self.s.status()['last_result'],'SKIPPED')

    def test_unprotected_start_is_not_a_valid_dual_print(self):
        self.s.arm_next(printer_idle=True)
        data=dict(self.start,source='direct_unprotected_file')
        self.assertEqual(self.s.begin(**data)['result'],'SKIPPED_UNVERIFIED_START')

    def test_cancelled_end_print_cannot_pretend_to_be_completed(self):
        self.arm()
        self.assertEqual(self.preflight()['evidence'],'REFUSED')
        self.assertEqual(self.s.status()['last_result'],'NOT_RUN')
        self.assertFalse(self.s.status()['active'])

    def test_cancel_print_abandon_clears_one_use_state(self):
        self.arm()
        r=self.s.abandon()
        self.assertEqual(r['status'],'NOT_RUN')
        self.assertFalse(r['print_already_manufactured'])
        self.assertFalse(self.s.status()['active'])
        self.assertFalse(self.s.status()['next_print_armed'])

    def test_end_marker_nonce_and_digest_bound_to_print(self):
        self.arm()
        with self.assertRaises(post.PostPrintRefused):
            self.marker(nonce='wrong')
        with self.assertRaises(post.PostPrintRefused):
            self.s.witness_final_marker(nonce=self.s._active['marker_nonce'],
                file_sha256=OTHER,from_trusted_processed_file=True)
        with self.assertRaises(post.PostPrintRefused):
            self.s.witness_final_marker(nonce=self.s._active['marker_nonce'],
                file_sha256=FILE,from_trusted_processed_file=False)
        self.marker()
        with self.assertRaises(post.PostPrintRefused):
            self.marker()
        self.assertTrue(self.s._active['file_done_marker'])

    def test_print_marker_is_not_movement_authorization(self):
        self.arm()
        self.marker()
        result=self.preflight()
        self.assertEqual(result['evidence'],'ELIGIBLE_FOR_SEPARATE_SUPERVISED_REVIEW')
        self.assertFalse(result['printer_motion_authorized'])

    def test_live_readings_must_have_prior_preflight(self):
        self.arm()
        self.marker()
        result=self.finish()
        self.assertEqual(result['status'],'NOT_RUN')
        self.assertIn('without prior',result['reason'])

    def test_repeated_postprint_measurements_and_preprint_drift(self):
        self.arm()
        self.marker()
        self.preflight()
        r=self.finish()
        self.assertEqual(r['status'],'PASS')
        self.assertEqual(r['pre_to_post_drift_xy_mm'],[.0055,-.0015])
        self.assertEqual(r['postprint_average_xy_mm'],[.0115,-.0095])
        self.assertTrue(r['postprint_repeatability_within_tolerance'])
        self.assertTrue(r['postprint_alignment_within_tolerance'])
        self.assertEqual(r['print_already_manufactured'],True)
        self.assertFalse(r['printer_print_authorized'])
        self.assertFalse(r['saved_offsets_modified'])
        self.assertFalse(r['commissioning_modified'])
        self.assertTrue(r['normal_end_print_must_continue'])
        self.assertFalse(r['automatic_retry'])

    def test_large_post_drift_is_reported_not_corrected(self):
        self.arm();self.marker();self.preflight()
        r=self.finish([[.042,-.005],[.043,-.005]])
        self.assertEqual(r['status'],'DRIFT_OUT_OF_TOLERANCE')
        self.assertFalse(r['postprint_alignment_within_tolerance'])
        self.assertEqual(r['postprint_repeatability_within_tolerance'],True)
        self.assertTrue(r['normal_end_print_must_continue'])

    def test_reused_camera_frame_cannot_claim_repeatability(self):
        self.arm();self.marker();self.preflight()
        evidence=[
            {"t0_sha256":"1"*64,"t1_sha256":"2"*64,
             "completed_monotonic_s":100.0},
            {"t0_sha256":"1"*64,"t1_sha256":"4"*64,
             "completed_monotonic_s":101.5}]
        r=self.finish(camera_capture_evidence=evidence)
        self.assertEqual(r['status'],'NOT_RUN')
        self.assertIn('reused a camera frame',r['reason'])

    def test_missing_four_image_provenance_refuses_pass(self):
        self.arm();self.marker();self.preflight()
        r=self.finish(camera_capture_evidence=None)
        self.assertEqual(r['status'],'NOT_RUN')
        self.assertIn('evidence pairs required',r['reason'])

    def test_repeated_images_too_quick_or_distant_refuse(self):
        for seconds in (100.01,500.):
            self.s=post.PostPrintSession();self.arm();self.marker();self.preflight()
            evidence=[
                {"t0_sha256":"1"*64,"t1_sha256":"2"*64,
                 "completed_monotonic_s":100.0},
                {"t0_sha256":"3"*64,"t1_sha256":"4"*64,
                 "completed_monotonic_s":seconds}]
            r=self.finish(camera_capture_evidence=evidence)
            self.assertEqual(r['status'],'NOT_RUN')
            self.assertIn('independently timed',r['reason'])

    def test_nonrepeatable_end_check_is_unstable(self):
        self.arm();self.marker();self.preflight()
        r=self.finish([[.011,-.007],[.049,-.006]])
        self.assertEqual(r['status'],'UNSTABLE')
        self.assertFalse(r['postprint_repeatability_within_tolerance'])

    def test_second_bad_nozzle_measurement_cannot_be_suppressed(self):
        self.arm();self.marker();self.preflight()
        r=self.finish([[.011,-.007],[float('nan'),-.006]])
        self.assertEqual(r['status'],'NOT_RUN')
        self.assertIn('Invalid fresh post-print',r['reason'])

    def test_motor_off_rehome_or_changed_offsets_refused(self):
        for bad in ({"motors_enabled":False},{"homing_epoch":"homing_next_002"},
                    {"current_offsets":[-.123,-.249]}):
            self.s=post.PostPrintSession();self.arm();self.marker()
            r=self.preflight(**bad)
            self.assertEqual(r['evidence'],'REFUSED')
            self.assertEqual(self.s.status()['last_result'],'NOT_RUN')

    def test_clearance_not_proven_refuses_prior_to_camera_travel(self):
        for receipt in (None,{},{"safe_path_qualified":True},
                        {"safe_path_qualified":True,"part_height_known":True}):
            self.s=post.PostPrintSession();self.arm();self.marker()
            x=self.preflight(travel_clearance_receipt=receipt)
            self.assertEqual(x['evidence'],'REFUSED')
            self.assertFalse(x['printer_motion_authorized'])

    def test_hot_nozzle_or_unconfirmed_camera_identity_refused(self):
        for bad in ({"camera_temperature_safe":False},
                    {"camera_identity_verified":False}):
            self.s=post.PostPrintSession();self.arm();self.marker()
            self.assertEqual(self.preflight(**bad)['evidence'],'REFUSED')

    def test_cancelled_print_even_with_spoofed_terminal_marker_refused(self):
        self.arm();self.marker()
        self.assertEqual(self.preflight(status='cancelled')['evidence'],'REFUSED')
        self.assertFalse(self.s.status()['active'])

    def test_virtual_sd_file_or_active_vaoc_cannot_cross_end(self):
        for bad in ({"file_sha256":OTHER},{"sd_active":False},
                    {"vaoc_active":True},{"autoxy_fault":True}):
            self.s=post.PostPrintSession();self.arm();self.marker()
            self.assertEqual(self.preflight(**bad)['evidence'],'REFUSED')

    def test_end_state_changed_after_preflight_refuses_end_readings(self):
        self.arm();self.marker();self.preflight()
        result=self.finish(motors_enabled=False)
        self.assertEqual(result['status'],'NOT_RUN')

    def test_duplicate_new_print_cannot_replace_active_measurement(self):
        self.arm()
        with self.assertRaises(post.PostPrintRefused):
            self.s.begin(**self.start)
        self.s.abandon()
        self.assertFalse(self.s.status()['next_print_armed'])

    def test_bounded_end_time_and_no_future_auto_restart(self):
        self.arm();self.marker();self.preflight()
        r=self.finish(measurement_latency_s=350)
        self.assertEqual(r['status'],'NOT_RUN')
        self.assertTrue(r['normal_end_print_must_continue'])
        self.assertFalse(r['automatic_retry'])
        self.assertFalse(self.s.status()['active'])

    def test_owner_supervised_clearance_ack_is_one_shot(self):
        self.s.arm_next(printer_idle=True,supervised_operator_clearance_ack=True)
        self.assertTrue(self.s.status()['supervised_owner_clearance_ack'])
        binding=self.s.begin(**self.start)
        self.assertTrue(binding['armed'])
        self.assertFalse(self.s.status()['supervised_owner_clearance_ack'])
        receipt={
            'owner_acknowledged_before_start':True,
            'owner_supervised_test':True,
            'print_session_generation':self.s._active['generation'],
        }
        self.marker()
        decision=self.preflight(travel_clearance_receipt=receipt)
        self.assertEqual(decision['clearance_mode'],'OWNER_SUPERVISED_ACK')
        self.assertFalse(decision['printer_motion_authorized'])
        data=self.finish(travel_clearance_receipt=receipt)
        self.assertEqual(data['status'],'PASS')
        self.assertEqual(data['clearance_basis'],'OWNER_SUPERVISED_ACK')
        self.assertFalse(data['mechanical_clearance_independently_verified'])

    def test_owner_supervised_clearance_ack_only_without_print_fails(self):
        self.s.arm_next(printer_idle=True,supervised_operator_clearance_ack=True)
        self.s.off()
        self.assertFalse(self.s.status()['supervised_owner_clearance_ack'])
        self.s.arm_next(printer_idle=True)
        self.s.begin(**self.start)
        self.marker()
        receipt={
            'owner_acknowledged_before_start':True,
            'owner_supervised_test':True,
            'print_session_generation':self.s._active['generation'],
        }
        self.assertEqual(self.preflight(travel_clearance_receipt=receipt)['evidence'],
                         'REFUSED')

    def test_owner_supervised_confirmation_must_match_generation(self):
        self.s.arm_next(printer_idle=True,supervised_operator_clearance_ack=True)
        self.s.begin(**self.start)
        self.marker()
        receipt={
            'owner_acknowledged_before_start':True,
            'owner_supervised_test':True,
            'print_session_generation':self.s._active['generation']-1,
        }
        self.assertEqual(self.preflight(travel_clearance_receipt=receipt)['evidence'],
                         'REFUSED')

    def test_owner_supervised_mode_does_not_bypass_core_safety(self):
        for bad in ({'motors_enabled':False},{'homing_epoch':'newhome_002'},
                    {'camera_temperature_safe':False},{'autoxy_fault':True},
                    {'status':'cancelled'},{'vaoc_active':True},
                    {'current_offsets':[0,0]}):
            self.s=post.PostPrintSession()
            self.s.arm_next(printer_idle=True,supervised_operator_clearance_ack=True)
            self.s.begin(**self.start)
            self.marker()
            receipt={
                'owner_acknowledged_before_start':True,
                'owner_supervised_test':True,
                'print_session_generation':self.s._active['generation'],
            }
            self.assertEqual(self.preflight(travel_clearance_receipt=receipt,
                                            **bad)['evidence'],'REFUSED')

    def test_owner_ack_was_not_a_print_auth_or_motion_permission(self):
        decision=self.s.arm_next(printer_idle=True,supervised_operator_clearance_ack=True)
        self.assertNotIn('printer_motion_authorized',decision)
        self.assertFalse(self.s.status()['active'])
        self.assertFalse(self.s.status()['last_result'])
        self.s.abandon()
        self.assertFalse(self.s.status()['next_print_armed'])

    def test_one_use_toggle_does_not_survive_new_process(self):
        self.s.arm_next(printer_idle=True)
        fresh=post.PostPrintSession()
        self.assertFalse(fresh.status()['next_print_armed'])


if __name__=="__main__":
    unittest.main()
