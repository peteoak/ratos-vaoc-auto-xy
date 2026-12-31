"""RatOS native end hook: one authenticated marker -> deferred optical check.

No real printer. Validates end-hook ordering, nonprinting condition,
one-use cancellation, normal END_PRINT and original IDEX M84 unchanged.
"""
import ast
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch,Mock
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
import auto_xy_postprint_operator_trial_rc16 as addon
from auto_xy_postprint_rc16_supervised import PostPrintSession

NAME='__AutoXY_RC16_'+'j'*24+'.gcode'
TOKEN='c'*64
SHA='d'*64
class Cmd:
    def __init__(self,nonce=TOKEN):self.nonce=nonce;self.messages=[]
    def get(self,key,default=''):return self.nonce if key=='TOKEN' else default
    def respond_info(self,m):self.messages.append(str(m))
class FakeGate:
    def __init__(self):
        self.data={
            'gcode_macro START_PRINT':{'is_printing_gcode':False},
            'print_stats':{'state':'printing','filename':NAME},
            'gcode_macro _VAOC':{'is_started':False},
            'toolhead':{'homed_axes':'xyz'},
            'heater_bed':{'temperature':60.,'target':0},
            'extruder':{'temperature':40.,'target':0},
            'extruder1':{'temperature':40.,'target':0},
        }
        self._protected_session={
            'filename':NAME,'phase':'FINISHING','invalid':False,
            'started':1.,'motor_signature':('m',)}
        self.report={
            'mode':'PRINT','status':'CALIBRATED_AND_VAOC_EXITED',
            'camera_transform':[[300.,0.],[0.,300.]],
            'final_error_mm':[.004,.005]}
        self._offsets=[.1,.2,.01]
        self._commission_data={'camera':'yes'}
        self._reuse_motor_callbacks_ready=True
        self.motor=('m',)
        self.phase='IDLE'
        self._vision_session_invalid=True
        self.busy=False
    def sts(self,n):return self.data[n]
    def _motion_motor_signature(self):return self.motor
    def offsets(self):return list(self._offsets)
    def flag(self,n):return False
    def check_camera_temps(self):return None
class HookTests(unittest.TestCase):
    def setUp(self):
        self.gate=FakeGate()
        self.obj=addon.AutoXYPostprintRC16.__new__(
            addon.AutoXYPostprintRC16)
        x=self.obj
        x.gate=self.gate
        x._handoff=SimpleNamespace(busy=False)
        x._cancel=SimpleNamespace(healthy=lambda:True)
        x._end_hook=SimpleNamespace(healthy=lambda:True)
        x._cancelled=False;x._owner_off=False;x._in_measure=False
        x._done=False;x._printing_began=True
        x._motion_invalid=True
        x._startup_event={'event':'homing:home_rails_begin'}
        x._poststart_event=None
        x._start_motor_signature=None;x._start_offsets=None
        x._start_epoch=None;x._start_report=None
        x._terminal_nonce_verified=False
        x._native_vaoc_active_print_qualified=False
        x._operator_trial_available=True
        x._native_fingerprints_match=lambda:True
        x._end_hook_pending=False;x._end_hook_nonce=None
        x._prepared={'nonce':TOKEN,'sha':SHA,'filename':NAME}
        x.session=PostPrintSession()
        x.session.arm_next(printer_idle=True,
            supervised_operator_clearance_ack=True)
        x._selected_live=lambda *a,**k:None
        x._cool_before_camera=lambda start:None
        x.reactor=SimpleNamespace(monotonic=lambda:100.)
        x.printer=SimpleNamespace(get_state_message=lambda:('OK','ready'))
        x.max_end_seconds=300.
        x.gcode=SimpleNamespace(run_script_from_command=Mock())
        self.cmd=Cmd()
    def test_signed_marker_only_sets_pending_no_vaoc_or_heater_commands(self):
        with patch.object(addon,'run_final_only_observation') as observer:
            self.obj.cmd_measure(self.cmd)
        observer.assert_not_called()
        self.assertTrue(self.obj._end_hook_pending)
        self.assertEqual(self.obj._end_hook_nonce,TOKEN)
        self.assertFalse(self.obj._done)
        self.obj.gcode.run_script_from_command.assert_not_called()
    def test_hook_on_original_nonprinting_end_print_reports_final_xy(self):
        self.obj.cmd_measure(self.cmd)
        def final(**kw):
            kw['watchdog']()
            ev=kw['live_evidence']()
            self.assertTrue(ev['original_end_print_preserved'])
            return {'status':'FINAL_ALIGNMENT_IN_TOLERANCE',
                    'operator_visible_text':'Final XY checked'}
        with patch.object(addon,'run_final_only_observation',side_effect=final):
            self.obj.cmd_end_hook(self.cmd)
        self.assertEqual(self.obj._last_result['status'],
                         'FINAL_ALIGNMENT_IN_TOLERANCE')
        self.assertFalse(self.obj._end_hook_pending)
        self.assertEqual(self.cmd.messages[-1],'Final XY checked')
        self.assertEqual(self.gate.offsets(),[.1,.2,.01])
    def test_end_hook_refuses_if_native_print_flag_still_true(self):
        self.obj.cmd_measure(self.cmd)
        self.gate.data['gcode_macro START_PRINT']['is_printing_gcode']=True
        with patch.object(addon,'run_final_only_observation') as observer:
            self.obj.cmd_end_hook(self.cmd)
        observer.assert_not_called()
        self.assertEqual(self.obj._last_result['status'],'NOT_RUN')
        self.assertIn('nonprinting state',self.obj._last_result['reason'])
    def test_unverified_macro_profile_refuses_even_with_owner_ack(self):
        self.obj.cmd_measure(self.cmd)
        self.obj._native_fingerprints_match=lambda:False
        with patch.object(addon,'run_final_only_observation') as observer:
            self.obj.cmd_end_hook(self.cmd)
        observer.assert_not_called()
        self.assertEqual(self.obj._last_result['status'],'NOT_RUN')
        self.assertIn('ACK=1 and exact loaded RatOS',self.obj._last_result['reason'])

    def test_operator_explicit_ack_enables_trial_without_config_override(self):
        self.obj.cmd_measure(self.cmd)
        self.assertFalse(self.obj._native_vaoc_active_print_qualified)
        self.assertTrue(self.obj._owner_supervised_trial_eligible())
        with patch.object(addon,'run_final_only_observation',return_value={
            'status':'FINAL_ALIGNMENT_IN_TOLERANCE',
            'operator_visible_text':'Final XY independent result'}) as ob:
            self.obj.cmd_end_hook(self.cmd)
        ob.assert_called_once()
        self.assertEqual(self.obj._last_result['status'],'FINAL_ALIGNMENT_IN_TOLERANCE')
        self.assertFalse(self.obj._end_hook_pending)
        self.assertEqual(self.gate.offsets(),[.1,.2,.01])

    def test_unarmed_cancel_or_second_marker_cannot_run(self):
        with patch.object(addon,'run_final_only_observation') as obs:
            self.obj.cmd_end_hook(self.cmd)
        obs.assert_not_called()
        self.obj.cmd_measure(self.cmd)
        self.obj.cmd_measure(self.cmd)
        self.assertFalse(self.obj._end_hook_pending)
    def test_real_post_model_home_or_motor_disable_never_arms_hook(self):
        for event in ('homing:home_rails_begin',
                      'stepper_enable:motor_off'):
            with self.subTest(event=event):
                self.setUp()
                self.obj._on_motion_event(event)
                self.obj.cmd_measure(self.cmd)
                self.assertFalse(self.obj._end_hook_pending)
    def test_ratos_empty_original_hook_interceptor_is_used_without_cfg_edits(self):
        raw=(ROOT/'src/auto_xy_postprint_operator_trial_rc16.py').read_text()
        self.assertIn('OwnerEndParkInterceptor(',raw)
        self.assertIn('native_end.install()',raw)
        self.assertNotIn("register_command('END_PRINT'",raw)
        self.assertNotIn("register_command('_USER_END_PRINT_PARK'",raw)

    def test_python39_and_no_direct_native_end_call(self):
        src=(ROOT/'src/auto_xy_postprint_operator_trial_rc16.py').read_text()
        self.assertTrue(ast.parse(src,feature_version=(3,9)).body)
        self.assertNotIn("register_command('END_PRINT'",src)
        self.assertNotIn("run_script_from_command('END_PRINT')",src)
if __name__=='__main__':
    unittest.main()
