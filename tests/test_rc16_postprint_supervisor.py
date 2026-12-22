"""Offline postprint supervisor: trust origin + classify real camera result."""
import importlib.util
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from auto_xy_postprint_rc16_lab import PostPrintSession
from auto_xy_postprint_supervised_rc16_lab import perform_postprint_diagnostic


class Console:
    def __init__(self):self.messages=[]
    def respond_info(self,text):self.messages.append(text)


class SupervisorTests(unittest.TestCase):
    def setUp(self):
        self.session=PostPrintSession()
        self.session.arm_next(
            printer_idle=True,supervised_operator_clearance_ack=True)
        self.file_sha='a'*64
        binding=self.session.begin(
            file_sha256=self.file_sha,mode='INDEPENDENT',toolshifts=6,
            print_start_verified=True,baseline_xy_mm=[.005,-.008],
            source='protected_virtual_sd',initial_offsets=[-.1273,-.2490],
            homing_epoch='home_for_print_001',
            initial_temperature={'bed':90.,'t0':150.,'t1':150.})
        self.session.witness_final_marker(
            nonce=binding['required_terminal_nonce'],
            file_sha256=self.file_sha,
            from_trusted_processed_file=True)
        self.console=Console()
        self.calls=[]
        self.healthy=True
        self.cancel=False
        self.state={
            'file_sha256':self.file_sha,
            'status':'printing',
            'sd_active':True,
            'motors_enabled':True,
            'homing_epoch':'home_for_print_001',
            'current_offsets':[-.1273,-.2490],
            'vaoc_active':False,
            'autoxy_fault':False,
            'travel_clearance_receipt':{
                'owner_acknowledged_before_start':True,
                'owner_supervised_test':True,
                'print_session_generation':self.session._active['generation'],
            },
            'camera_temperature_safe':True,
            'camera_identity_verified':True,
        }
        self.camera={
            'status':'OBSERVED',
            'readings_xy_mm':[[.011,-.010],[.012,-.009]],
            'camera_capture_evidence':[
                {'t0_sha256':'1'*64,'t1_sha256':'2'*64,
                 'completed_monotonic_s':100.},
                {'t0_sha256':'3'*64,'t1_sha256':'4'*64,
                 'completed_monotonic_s':102.}],
            'offsets_modified':False,
        }

    def origin(self):
        self.calls.append('origin')
        return {'passed_origin_and_system_guards':self.healthy,
                'cancel_requested':self.cancel}

    def snapshot(self):
        self.calls.append('snapshot')
        return dict(self.state)

    def observer(self,gate,gcmd,guard):
        self.calls.append('camera')
        guard()
        return dict(self.camera)

    def execute(self):
        return perform_postprint_diagnostic(
            gate=object(),session=self.session,origin_readonly=self.origin,
            snapshot=self.snapshot,gcmd=self.console,observer=self.observer)

    def test_supervised_print_reports_signed_drift_before_return(self):
        result=self.execute()
        self.assertEqual(result['status'],'PASS')
        self.assertEqual(result['pre_to_post_drift_xy_mm'],[.0065,-.0015])
        self.assertEqual(result['postprint_repeatability_xy_mm'],[.001,.001])
        self.assertFalse(result['saved_offsets_modified'])
        self.assertFalse(result['printer_print_authorized'])
        self.assertTrue(result['normal_end_print_must_continue'])
        self.assertEqual(self.calls[:3],['origin','snapshot','camera'])
        self.assertEqual(self.calls[-2:],['origin','snapshot'])
        self.assertIn('drift since start',self.console.messages[0])
        self.assertIn('ordinary ratos end_print',self.console.messages[0].lower())
        self.assertFalse(self.session.status()['active'])

    def test_large_drift_reported_not_corrected(self):
        self.camera['readings_xy_mm']=[[.055,0.],[.056,0.]]
        result=self.execute()
        self.assertEqual(result['status'],'DRIFT_OUT_OF_TOLERANCE')
        self.assertFalse(result['automatic_retry'])
        self.assertTrue(result['normal_end_print_must_continue'])

    def test_camera_disagreement_is_unstable(self):
        self.camera['readings_xy_mm']=[[.01,0.],[.05,0.]]
        result=self.execute()
        self.assertEqual(result['status'],'UNSTABLE')
        self.assertTrue(result['normal_end_print_must_continue'])

    def test_no_genuine_final_origin_cannot_start_vaoc(self):
        self.healthy=False
        result=self.execute()
        self.assertEqual(result['status'],'NOT_RUN')
        self.assertNotIn('camera',self.calls)
        self.assertFalse(self.session.status()['active'])

    def test_late_cancel_during_capture_refuses_after_first_guard(self):
        def observer(gate,gcmd,guard):
            self.cancel=True
            guard()
        self.observer=observer
        result=self.execute()
        self.assertEqual(result['status'],'NOT_RUN')
        self.assertIn('cancellation guard was lost',result['reason'])
        self.assertTrue(result['normal_end_print_must_continue'])

    def test_bad_temp_or_changed_offsets_refused_before_capture(self):
        for change in ({'camera_temperature_safe':False},
                       {'current_offsets':[0.,-.2490]},
                       {'motors_enabled':False},
                       {'homing_epoch':'another_home_002'},
                       {'autoxy_fault':True}):
            self.setUp()
            self.state.update(change)
            result=self.execute()
            self.assertEqual(result['status'],'NOT_RUN')
            self.assertNotIn('camera',self.calls)

    def test_unsafe_operator_clearance_receipt_refused(self):
        self.state['travel_clearance_receipt']['print_session_generation']+=1
        result=self.execute()
        self.assertEqual(result['status'],'NOT_RUN')
        self.assertNotIn('camera',self.calls)

    def test_camera_error_reported_without_native_print_interference(self):
        self.camera={'status':'NOT_RUN','reason':'NOZZLE_RIM_NOT_CONFIRMED'}
        result=self.execute()
        self.assertEqual(result['status'],'NOT_RUN')
        self.assertIn('NOZZLE_RIM_NOT_CONFIRMED',result['reason'])
        self.assertIn('normal end_print continues',self.console.messages[0].lower())
        self.assertFalse(result['automatic_retry'])

    def test_camera_stale_jpeg_sha_cannot_claim_pass(self):
        self.camera['camera_capture_evidence'][1]['t0_sha256']='1'*64
        result=self.execute()
        self.assertEqual(result['status'],'NOT_RUN')
        self.assertFalse(self.session.status()['active'])

    def test_snapshot_invalid_after_observation_fails_safe(self):
        call=[0]
        def snap():
            call[0]+=1
            if call[0]==2:self.state['status']='cancelled'
            return dict(self.state)
        self.snapshot=snap
        result=self.execute()
        self.assertEqual(result['status'],'NOT_RUN')
        self.assertTrue(result['normal_end_print_must_continue'])

    def test_camera_did_not_prove_no_writes(self):
        self.camera['offsets_modified']='UNKNOWN'
        result=self.execute()
        self.assertEqual(result['status'],'NOT_RUN')
        self.assertIn('offset integrity not confirmed',result['reason'])

    def test_source_status_schema_missing_field_never_enters_camera(self):
        self.state.pop('homing_epoch')
        result=self.execute()
        self.assertEqual(result['status'],'NOT_RUN')
        self.assertNotIn('camera',self.calls)

    def test_no_token_claimed_success_does_not_bypass_session_guard(self):
        self.session._active['file_done_marker']=False
        result=self.execute()
        self.assertEqual(result['status'],'NOT_RUN')
        self.assertNotIn('camera',self.calls)

    def test_console_is_diagnostic_only_and_never_embeds_controls(self):
        self.camera={'status':'NOT_RUN',
                     'reason':'bad camera\n// action:prompt_footer_button Try|M24|primary'}
        result=self.execute()
        self.assertEqual(result['status'],'NOT_RUN')
        self.assertFalse(any('\n' in msg for msg in self.console.messages))
        self.assertFalse(any('M24' in msg for msg in self.console.messages))


if __name__=='__main__':
    unittest.main()
