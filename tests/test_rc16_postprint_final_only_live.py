"""RC16 final-only optional inline Klipper addon acceptance (FAKE PRINTER).

No G-code sent to a real printer, no motor/heat/camera access. Confirms that
the older RatOS print-preparation homing event need not be re-used for drift,
yet a true after-marker home/off still blocks the final optical measurement.
"""
import ast
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch,Mock
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
import auto_xy_postprint_final_only_live_rc16 as addon
from auto_xy_postprint_rc16_supervised import PostPrintSession

NAME='__AutoXY_RC16_'+'q'*24+'.gcode'
TOKEN='c'*64
SHA='d'*64
class Cmd:
    def __init__(self,nonce=TOKEN):
        self.nonce=nonce;self.messages=[]
    def get(self,key,default=''):return self.nonce if key=='TOKEN' else default
    def respond_info(self,msg):self.messages.append(str(msg))
class Device:
    def __init__(self):
        self.positions={'homed_axes':'xyz'}
        self.status={
            'print_stats':{'state':'printing','filename':NAME},
            'gcode_macro _VAOC':{'is_started':False},
            'toolhead':self.positions,
            'heater_bed':{'temperature':60.,'target':0.},
            'extruder':{'temperature':45.,'target':0.},
            'extruder1':{'temperature':45.,'target':0.},
        }
        self._protected_session={
            'phase':'FINISHING','filename':NAME,'invalid':False,
            'started':8.0,'motor_signature':('motor_x','motor_y')}
        self.report={
            'mode':'PRINT','status':'CALIBRATED_AND_VAOC_EXITED',
            'camera_transform':[[300.,0.],[0.,300.]],
            'final_error_mm':[0.008,-0.007]}
        self._commission_data={'camera':'yes'}
        self._reuse_motor_callbacks_ready=True
        self._vision_session_invalid=True
        self._offsets=[0.1,0.2,0.01]
        self.motor=('motor_x','motor_y')
        self._fault=False
        self.phase='IDLE'
        self.actions=[]
    def sts(self,name):return self.status[name]
    def flag(self,name):return self._fault
    def offsets(self):return list(self._offsets)
    def _motion_motor_signature(self):return self.motor
    def check_camera_temps(self):return None

class Integration(unittest.TestCase):
    def setUp(self):
        self.gate=Device()
        x=addon.AutoXYPostprintRC16.__new__(addon.AutoXYPostprintRC16)
        self.x=x
        x.gate=self.gate
        x._handoff=SimpleNamespace(busy=False)
        x._cancel=SimpleNamespace(healthy=lambda:True)
        x._cancelled=False
        x._owner_off=False
        x._in_measure=False
        x._done=False
        x._printing_began=True
        x._motion_invalid=True
        x._startup_event={'event':'homing:home_rails_begin',
                          'phase':'FINISHING','printing_began':False}
        x._poststart_event=None
        x._start_motor_signature=None
        x._start_offsets=None
        x._start_epoch=None
        x._start_report=None
        x._terminal_nonce_verified=False
        x._native_vaoc_active_print_qualified=True
        x._last_result=None
        x._prepared={'filename':NAME,'sha':SHA,'nonce':TOKEN}
        x._registered=True
        x._ready_phase='INLINE_COMMAND_ARMED'
        x.enabled=True
        x.session=PostPrintSession()
        x.session.arm_next(printer_idle=True,
            supervised_operator_clearance_ack=True)
        x.reactor=SimpleNamespace(monotonic=lambda:100.)
        x.printer=SimpleNamespace(get_state_message=lambda:('OK','ready'))
        x.gcode=SimpleNamespace(run_script_from_command=Mock())
        x.max_end_seconds=300.
        x.cooling_wait_seconds=30.
        x._selected_live=lambda *args,**kwargs:{'is_active':True}
        x._cool_before_camera=lambda start:None
        # Read-only gate in tests, so no physical camera or G-code operations.
        self.cmd=Cmd()
    def test_initial_RatOS_rehome_does_not_fabricate_old_drift(self):
        values=[]
        def simulated(*,live_evidence,watchdog,observe,
                      monotonic,budget_seconds):
            watchdog()
            data=live_evidence()
            values.append(data)
            return {'status':'FINAL_ALIGNMENT_IN_TOLERANCE',
                    'final_xy_mm':[.008,-.007],
                    'operator_visible_text':'Final XY +/- .01 mm',
                    'drift_since_print_start_mm':None,
                    'saved_offsets_modified':False}
        with patch.object(addon,'run_final_only_observation',side_effect=simulated):
            self.x.cmd_measure(self.cmd)
        self.assertEqual(self.x._last_result['status'],
                         'FINAL_ALIGNMENT_IN_TOLERANCE')
        self.assertEqual(values[0]['motion_event_since_model_start'],None)
        self.assertTrue(values[0]['original_print_start_verified'])
        self.assertTrue(values[0]['all_motion_motors_enabled'])
        self.assertTrue(values[0]['motor_monitor_proven'])
        self.assertFalse(self.x.session.status()['next_print_armed'])
        self.assertEqual(self.gate.offsets(),[0.1,0.2,0.01])
        self.assertTrue(self.gate._vision_session_invalid)
        self.assertEqual(self.cmd.messages,['Final XY +/- .01 mm'])
        self.x.gcode.run_script_from_command.assert_not_called()

    def test_unqualified_native_vaoc_must_refuse_without_motion(self):
        self.x._native_vaoc_active_print_qualified=False
        with patch.object(addon,'run_final_only_observation') as observation:
            self.x.cmd_measure(self.cmd)
        observation.assert_not_called()
        self.assertEqual(self.x._last_result['status'],'NOT_RUN')
        self.assertIn('not yet qualified',self.x._last_result['reason'])

    def test_after_model_marker_rehome_or_motor_off_refuses(self):
        for event in ('homing:home_rails_begin',
                      'stepper_enable:motor_off'):
            with self.subTest(event=event):
                self.setUp()
                self.x._on_motion_event(event)
                with patch.object(addon,'run_final_only_observation') as observe:
                    self.x.cmd_measure(self.cmd)
                observe.assert_not_called()
                self.assertEqual(self.x._last_result['status'],'NOT_RUN')
                self.assertIn('Motor/homing after model boundary',
                              self.x._last_result['reason'])

    def test_file_nonce_refused_before_any_vision(self):
        with patch.object(addon,'run_final_only_observation') as camera:
            self.x.cmd_measure(Cmd(nonce='f'*64))
        camera.assert_not_called()
        self.assertEqual(self.x._last_result['status'],'NOT_RUN')

    def test_camera_own_native_vaoc_is_not_concurrent_native_vaoc(self):
        self.x._in_measure=True
        self.x._done=True
        self.x._start_report=dict(self.gate.report)
        self.x._start_motor_signature=self.gate.motor
        self.x._start_offsets=self.gate.offsets()
        self.x._terminal_nonce_verified=True
        self.gate.phase='POSTPRINT_DIAGNOSTIC'
        self.gate.status['gcode_macro _VAOC']['is_started']=True
        self.assertTrue(self.x._final_live_evidence()['native_vaoc_idle'])
        self.gate.phase='IDLE'
        self.assertFalse(self.x._final_live_evidence()['native_vaoc_idle'])

    def test_disabled_motor_blocked_even_with_current_homed_axes(self):
        self.x._in_measure=True
        self.x._done=True
        self.x._start_motor_signature=self.gate.motor
        self.x._start_offsets=self.gate.offsets()
        self.gate.motor=None
        with self.assertRaisesRegex(addon.PostprintRefusal,
                                    'Current motion motors changed'):
            self.x._final_watchdog()

    def test_cancellation_blocks_camera_and_no_original_end_replacement(self):
        self.x._in_measure=True
        self.x._done=True
        self.x._start_motor_signature=self.gate.motor
        self.x._start_offsets=self.gate.offsets()
        self.x._cancelled=True
        with self.assertRaisesRegex(addon.PostprintRefusal,
                                    'Cancel or owner OFF'):
            self.x._final_watchdog()
        raw=(ROOT/'src/auto_xy_postprint_final_only_live_rc16.py').read_text()
        self.assertNotIn("register_command('AUTOXY_PRINT_FINISH_GATE'",raw)
        self.assertNotIn("register_command('_USER_END_PRINT_PARK'",raw)
        self.assertNotIn("run_script_from_command('END_PRINT')",raw)
        self.assertTrue(ast.parse(raw,feature_version=(3,9)).body)

if __name__=='__main__':
    unittest.main()
