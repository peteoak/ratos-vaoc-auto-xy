"""RC16 inline Klipper lifecycle — zero Klipper/motor/camera side effects."""
import ast
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
import auto_xy_postprint_inline_runtime_rc16 as inline
from auto_xy_postprint_rc16_supervised import PostPrintSession

NAME='__AutoXY_RC16_'+'a'*24+'.gcode'
SHA='b'*64
TOKEN='c'*64

class Command:
    def __init__(self,token=TOKEN):
        self.token=token
        self.messages=[]
    def get(self,name,default=''):
        return self.token if name=='TOKEN' else default
    def respond_info(self,msg):
        self.messages.append(str(msg))
    def error(self,msg):
        return RuntimeError(msg)

class InlineSessionTests(unittest.TestCase):
    def setUp(self):
        self.sd=SimpleNamespace(
            get_status=lambda now:{
                'is_active':True,'file_path':'/unittest/'+NAME,
                'file_position':10100,'file_size':10200})
        self.printer=SimpleNamespace(
            lookup_object=lambda obj,*args:self.sd if obj=='virtual_sdcard' else None)
        self.st={
            'print_stats':{'state':'printing','filename':NAME},
            'heater_bed':{'temperature':60},
            'extruder':{'temperature':180,'target':0},
            'extruder1':{'temperature':180,'target':0},
            'gcode_macro _VAOC':{'is_started':False},
        }
        self.ps={
            'filename':NAME,'phase':'FINISHING','started':123.45,
            'motor_signature':('abc',),'invalid':False}
        self.report={'mode':'PRINT','status':'CALIBRATED_AND_VAOC_EXITED',
                     'final_error_mm':[0.001,-0.002]}
        self.gate=SimpleNamespace(
            sts=lambda n:self.st[n],_protected_session=self.ps,
            report=self.report,offsets=lambda:[1.,2.,0.],
            flag=lambda n:False, pending_toolshifts=3,
            _motion_motor_signature=lambda:('abc',),
            _vision_session_invalid=False,
            _commission_data={'camera':'real'})
        self.obj=inline.AutoXYPostprintRC16.__new__(
            inline.AutoXYPostprintRC16)
        x=self.obj
        x.enabled=True
        x._registered=True
        x._ready_phase='INLINE_COMMAND_ARMED'
        x._cancel=SimpleNamespace(healthy=lambda:True)
        x._handoff=SimpleNamespace(busy=False,installed=True)
        x.gate=self.gate
        x.printer=self.printer
        x.reactor=SimpleNamespace(monotonic=lambda:150.0)
        x.gcode=SimpleNamespace(run_script_from_command=Mock())
        x.session=PostPrintSession()
        x._prepared=None
        x._cancelled=False
        x._owner_off=False
        x._in_measure=False
        x._done=False
        x._motion_invalid=False
        x._start_motor_signature=None
        x._start_offsets=None
        x._start_epoch=None
        x._last_result=None
        x._next_print_refused=''
        x._cancel=SimpleNamespace(healthy=lambda:True)
        x._file_dummy=SimpleNamespace(
             st_dev=1,st_ino=2,st_size=10200,st_mtime_ns=3,st_ctime_ns=4)
        def arm_and_reserve():
            x.session.arm_next(printer_idle=True,
                               supervised_operator_clearance_ack=True)
            x.accept_prepared_print(
                stage_name=NAME,output_sha256=SHA,
                seal={'stage_name':NAME,'final_postprint_sha256':SHA,
                      'postprint_wrapper_command':'AUTOXY_POSTPRINT_MEASURE',
                      'native_end_print_preserved_verbatim':True,
                      'postprint_terminal_nonce':TOKEN,
                      'verified_fingerprint':[1,2,10200,3,4]},
                fingerprint=[1,2,10200,3,4],original='private.gcode')
        self.arm_and_reserve=arm_and_reserve

    def test_python39_and_no_end_or_finish_handler_override(self):
        raw=(ROOT/'src/auto_xy_postprint_inline_runtime_rc16.py').read_text()
        self.assertTrue(ast.parse(raw,feature_version=(3,9)).body)
        self.assertNotIn("register_command('_USER_END_PRINT_PARK'",raw)
        self.assertNotIn("register_command('AUTOXY_PRINT_FINISH_GATE'",raw)
        self.assertNotIn('def cmd_success_end(',raw)
        self.assertNotIn('run_script_from_command(\'END_PRINT\')',raw)

    def test_preprint_homing_and_motor_off_do_not_consume_next(self):
        self.arm_and_reserve()
        x=self.obj
        self.ps['phase']='STARTING'
        x._on_motion_event('homing:home_rails_begin')
        x._on_motion_event('stepper_enable:motor_off')
        self.assertTrue(x.session.status()['next_print_armed'])
        self.assertFalse(x._motion_invalid)
        self.ps['phase']='FINISHING'
        x._on_motion_event('stepper_enable:motor_off')
        self.assertTrue(x._motion_invalid,repr({
            'protected':x.gate._protected_session,
            'prepared':x._prepared,
            'filename':x._prepared['filename'] if x._prepared else None}))

    def test_noneligible_print_consumes_one_shot_opt_in(self):
        self.obj.session.arm_next(printer_idle=True,
                                 supervised_operator_clearance_ack=True)
        self.obj.consume_ineligible_print('COPY_MODE')
        self.assertFalse(self.obj.session.status()['next_print_armed'])
        self.assertEqual(self.obj._last_result['status'],'SKIPPED')

    def test_failed_expected_preflight_returns_without_blocking_native_end(self):
        self.arm_and_reserve()
        cmd=Command(token='0'*64)
        self.obj.cmd_measure(cmd)
        self.assertEqual(self.obj._last_result['status'],'NOT_RUN')
        self.assertFalse(self.obj.session.status()['next_print_armed'])
        self.assertFalse(self.obj._in_measure)
        self.assertFalse(self.obj._done)
        self.obj.gcode.run_script_from_command.assert_not_called()
        self.assertTrue(any('Continuing ORIGINAL RatOS END_PRINT' in m
                            for m in cmd.messages))

    def test_reviewed_pr58_native_sd_open_callback_is_noop_not_token_reset(self):
        self.arm_and_reserve()
        self.obj._handoff.busy=True
        self.obj.begin_native_sd_open(NAME)
        self.obj.end_native_sd_open()
        self.assertTrue(self.obj.session.status()['next_print_armed'])
        self.assertEqual(self.obj._prepared['nonce'],TOKEN)
        with self.assertRaises(inline.PostprintRefusal):
            self.obj.begin_native_sd_open('another.gcode')

    def test_operator_off_during_selected_print_skips_diagnostic(self):
        self.arm_and_reserve()
        self.obj.cmd_next_off(Command())
        self.obj.cmd_measure(Command())
        self.assertEqual(self.obj._last_result['status'],'NOT_RUN')
        self.obj.gcode.run_script_from_command.assert_not_called()

    def test_cancelled_prepared_session_never_allows_measurement(self):
        self.arm_and_reserve()
        self.obj._cancel_requested()
        self.obj.cmd_measure(Command())
        self.assertEqual(self.obj._last_result['status'],'NOT_RUN')
        self.obj.gcode.run_script_from_command.assert_not_called()

    def test_active_motion_invalidates_without_consuming_preprint_homing(self):
        self.arm_and_reserve()
        self.obj._on_motion_event('homing:home_rails_begin')
        self.obj.cmd_measure(Command())
        self.assertEqual(self.obj._last_result['status'],'NOT_RUN')

    def test_real_selected_status_wrong_filename_cannot_run(self):
        self.arm_and_reserve()
        self.st['print_stats']['filename']='some_other_file.gcode'
        self.obj.cmd_measure(Command())
        self.assertEqual(self.obj._last_result['status'],'NOT_RUN')

    def test_arm_consumed_at_end_not_during_preprint(self):
        self.arm_and_reserve()
        self.assertTrue(self.obj.session.status()['next_print_armed'])
        # No postprint native preprint finish-gate hook exists to consume it.
        # The selected print's first authenticated inline command consumes it.
        with patch.object(self.obj,'_selected_live',return_value={}),\
             patch.object(self.obj,'_cool_before_camera',return_value=None),\
             patch.object(inline,'perform_postprint_diagnostic',
                          return_value={'status':'PASS','saved_offsets_modified':False}):
            self.obj.cmd_measure(Command())
        self.assertEqual(self.obj._last_result['status'],'PASS',
                         repr(self.obj._last_result))
        self.assertFalse(self.obj.session.status()['next_print_armed'])
        self.assertTrue(self.obj._done)
        self.obj.gcode.run_script_from_command.assert_not_called()

    def test_duplicate_inline_command_fails_closed(self):
        self.arm_and_reserve()
        self.obj._done=True
        self.obj.cmd_measure(Command())
        self.assertEqual(self.obj._last_result['status'],'NOT_RUN')

if __name__=='__main__':
    unittest.main()
