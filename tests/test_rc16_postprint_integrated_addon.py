"""RC16 postprint active addon mock integration, no actual camera/motors."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from auto_xy_postprint_rc16 import AutoXYPostprintRC16


class DummyGcmd:
    def __init__(self,values=None):
        self.values=values or {}
        self.infos=[]
    def get(self,key,default=None):
        return self.values.get(key,default)
    def get_int(self,key,default=0,minval=None,maxval=None):
        value=int(self.values.get(key,default))
        if (minval is not None and value<minval
                or maxval is not None and value>maxval):raise ValueError('range')
        return value
    def error(self,msg):return RuntimeError(msg)
    def respond_info(self,msg):self.infos.append(msg)


class Gcode:
    def __init__(self):
        self.ready_gcode_handlers={}
        self.gcode_handlers=self.ready_gcode_handlers
        self.calls=[]
    def register_command(self,name,fn,desc=None):
        old=self.ready_gcode_handlers.get(name)
        if fn is None:self.ready_gcode_handlers.pop(name,None)
        else:self.ready_gcode_handlers[name]=fn
        return old
    def run_script_from_command(self,text):
        self.calls.append('run '+text)
        for line in text.strip().splitlines():
            command=line.split()[0]
            self.ready_gcode_handlers[command](DummyGcmd())


class Reactor:
    def __init__(self):self.now=100.
    def monotonic(self):return self.now
    def pause(self,when):self.now=when


class Printer:
    def __init__(self,gcode,reactor,gate,sd,handoff):
        self.gcode=gcode
        self.reactor=reactor
        self.gate=gate
        self.sd=sd
        self.handoff=handoff
        self.events={}
        self.extension=None
    def get_reactor(self):return self.reactor
    def lookup_object(self,name,default=None):
        lookup={'gcode':self.gcode,'auto_xy_gate':self.gate,
                'auto_xy_ratos_handoff_rc16':self.handoff,
                'virtual_sdcard':self.sd,
                'auto_xy_postprint_rc16':self.extension}
        return lookup.get(name,default)
    def register_event_handler(self,name,callback):
        self.events.setdefault(name,[]).append(callback)
    def get_state_message(self):return 'Printer is ready','ready'


class Config:
    def __init__(self,printer):self.printer=printer
    def get_printer(self):return self.printer
    def getboolean(self,name,default=False):return True if name=='enabled' else default
    def getfloat(self,name,default,**kwargs):return default


class SD:
    def __init__(self):
        self.active=False
        self.pos=1200
        self.size=1500
        self.file='__AutoXY_RC16_'+'c'*24+'.gcode'
    def get_status(self,now):
        return {'is_active':self.active,'file_position':self.pos,
                'file_size':self.size,
                'file_path':'/home/pi/printer_data/gcodes/'+self.file}


class Gate:
    def __init__(self,sd):
        self.sd=sd
        self.protected_print_enabled=True
        self.busy=False
        self.pending_toolshifts=3
        self._protected_session=None
        self._vision_session_invalid=False
        self._commission_data={'tool0':{},'tool1':{}}
        self.report={'status':'CALIBRATED_AND_VAOC_EXITED','mode':'PRINT',
                     'final_error_mm':[.008,-.003],
                     'final_offsets':[-.12,-.23,.0225]}
        self._offsets=[-.12,-.23,.0225]
        self.temp=90.
        self.hotend_target=0.
        self.overheat=False
        self.motor=True
        self.printstate='complete'
    def enabled(self):return True
    def offsets(self):return list(self._offsets)
    def flag(self,key):return False
    def _motion_motor_signature(self):
        return ('motors_all_on_01',) if self.motor else None
    def sts(self,name):
        if name=='print_stats':
            return {'filename':self.sd.file,'state':self.printstate}
        if name=='gcode_macro _VAOC':return {'is_started':False}
        if name=='extruder':return {'temperature':self.temp,
                                   'target':self.hotend_target}
        if name=='extruder1':return {'temperature':self.temp,
                                    'target':self.hotend_target}
        if name=='heater_bed':return {'temperature':90.,'target':90.}
        raise KeyError(name)
    def check_camera_temps(self):
        if self.overheat or self.temp>155.:raise RuntimeError('Hotend over camera cap')
        return True


class Handoff:
    def __init__(self):
        self.installed=True
        self.busy=False
        self._postprint=None


class PostprintLiveMockTests(unittest.TestCase):
    def setUp(self):
        self.gcode=Gcode()
        self.reactor=Reactor()
        self.sd=SD()
        self.gate=Gate(self.sd)
        self.handoff=Handoff()
        self.printer=Printer(self.gcode,self.reactor,self.gate,self.sd,self.handoff)
        self.logs=[]
        def native_end(gcmd):
            self.logs.append('native END_PRINT before hook')
            self.gcode.ready_gcode_handlers['_USER_END_PRINT_PARK'](gcmd)
            self.logs.append('native END_PRINT after hook')
        def native_hook(gcmd):self.logs.append('native original hook')
        def native_finish(gcmd):
            self.logs.append('native protected FINISH_GATE')
        def cancel(gcmd):
            self.logs.append('native cancel entry')
            self.gcode.ready_gcode_handlers['END_PRINT'](gcmd)
            self.logs.append('native cancel done')
        self.gcode.register_command('END_PRINT',native_end)
        self.gcode.register_command('_USER_END_PRINT_PARK',native_hook)
        self.gcode.register_command('AUTOXY_PRINT_FINISH_GATE',native_finish)
        self.gcode.register_command('CANCEL_PRINT',cancel)
        self.addon=AutoXYPostprintRC16(Config(self.printer))
        self.printer.extension=self.addon
        self.handoff._postprint=self.addon
        self.addon._on_ready()

    def arm(self):
        cmd=DummyGcmd({'ACK':'1'})
        self.addon.cmd_next_on(cmd)
        self.assertTrue(self.addon.wants_next_print())

    def prepared(self):
        self.arm()
        proof={'stage_name':self.sd.file,
               'final_postprint_sha256':'a'*64,
               'postprint_terminal_nonce':'b'*64,
               'verified_fingerprint':[1,2,3,4,5]}
        self.addon.accept_prepared_print(
            stage_name=self.sd.file,output_sha256='a'*64,
            seal=proof,fingerprint=proof['verified_fingerprint'],
            original='original.gcode')
        self.sd.active=True
        self.gate.printstate='printing'
        self.gate._protected_session={
            'phase':'FINISHING','invalid':False,'filename':self.sd.file,
            'motor_signature':('motors_all_on_01',),'started':100.2}
        self.gcode.ready_gcode_handlers['AUTOXY_PRINT_FINISH_GATE'](
            DummyGcmd())
        self.assertTrue(self.addon.session.status()['active'])

    def test_installed_hook_and_cancel_guard_attached_to_real_command_table(self):
        self.assertTrue(self.addon._hook_installed)
        self.assertTrue(self.addon._cancel_interceptor.healthy())
        self.assertTrue(self.handoff._postprint is self.addon)

    def test_next_on_requires_explicit_ack_and_idle(self):
        with self.assertRaisesRegex(RuntimeError,'ACK=1'):
            self.addon.cmd_next_on(DummyGcmd())
        self.arm()
        self.assertTrue(self.addon.get_status(0)['owner_mechanical_clearance_ack'])
        self.sd.active=True
        with self.assertRaises(RuntimeError):
            self.addon.cmd_next_on(DummyGcmd({'ACK':'1'}))

    def test_ineligible_print_consumes_optin_and_never_seals(self):
        self.arm()
        self.addon.consume_ineligible_print('COPY_OR_MIRROR')
        self.assertFalse(self.addon.wants_next_print())
        self.assertEqual(self.addon._last_result['status'],'SKIPPED')

    def test_full_guarded_success_invokes_native_end_exactly_once(self):
        self.prepared()
        seen=[]
        def fake_supervisor(**kw):
            seen.append('observer called')
            self.assertTrue(kw['origin_readonly']()['passed_origin_and_system_guards'])
            snapshot=kw['snapshot']()
            self.assertEqual(snapshot['file_sha256'],'a'*64)
            self.assertTrue(snapshot['travel_clearance_receipt'][
                'owner_acknowledged_before_start'])
            # Reuse the REAL session's no-movement end-of-print proof,
            # not just a mocked supervisor. Without a witnessed terminal
            # marker, the old integrated beta always refused to measure.
            preflight=kw['session'].preflight_end(**snapshot)
            self.assertEqual(
                preflight['evidence'],
                'ELIGIBLE_FOR_SEPARATE_SUPERVISED_REVIEW')
            return {'status':'PASS','normal_end_print_must_continue':True}
        with patch('auto_xy_postprint_rc16.perform_postprint_diagnostic',
                   side_effect=fake_supervisor):
            self.addon.cmd_success_end(DummyGcmd({'TOKEN':'b'*64}))
        self.assertEqual(seen,['observer called'])
        self.assertEqual(self.logs.count('native END_PRINT before hook'),1)
        self.assertEqual(self.logs.count('native END_PRINT after hook'),1)
        self.assertEqual(self.logs.count('native original hook'),1)
        self.assertEqual(self.addon._last_result['status'],'PASS')
        self.assertIsNone(self.addon._prepared)

    def test_integrated_beta_latches_final_marker_only_after_authenticated_sd_end(self):
        self.prepared()
        self.assertFalse(self.addon.session._active['file_done_marker'])
        self.sd.pos=200
        with self.assertRaisesRegex(RuntimeError,'terminal 1024'):
            self.addon.cmd_success_end(DummyGcmd({'TOKEN':'b'*64}))
        self.assertFalse(self.addon.session._active['file_done_marker'])
        self.sd.pos=1200
        self.addon.cmd_success_end(DummyGcmd({'TOKEN':'b'*64}))
        self.assertIsNone(self.addon.session._active)
        self.assertEqual(self.logs.count('native END_PRINT after hook'),1)

    def test_off_after_sealed_begin_preserves_native_end(self):
        self.prepared()
        self.addon.cmd_next_off(DummyGcmd())
        self.addon.cmd_success_end(DummyGcmd({'TOKEN':'b'*64}))
        self.assertEqual(self.logs.count('native END_PRINT before hook'),1)
        self.assertNotIn('observer',self.logs)

    def test_stop_after_motor_off_keeps_native_end_but_no_camera(self):
        self.prepared()
        self.gate.motor=False
        for h in self.printer.events.get('stepper_enable:motor_off',[]):
            h()
        self.assertFalse(self.addon.session.status()['active'])
        self.addon.cmd_success_end(DummyGcmd({'TOKEN':'b'*64}))
        self.assertEqual(self.logs.count('native END_PRINT after hook'),1)

    def test_original_cancel_skips_postprint(self):
        self.prepared()
        self.gcode.ready_gcode_handlers['CANCEL_PRINT'](DummyGcmd())
        self.assertTrue(self.addon._last_result)
        self.assertEqual(self.logs.count('native END_PRINT before hook'),1)
        self.assertIsNone(self.addon._prepared)
        self.assertFalse(self.addon.session.status()['active'])

    def test_early_terminal_command_from_console_fails_without_native_end(self):
        self.prepared()
        self.sd.pos=200
        with self.assertRaisesRegex(RuntimeError,'terminal 1024'):
            self.addon.cmd_success_end(DummyGcmd({'TOKEN':'b'*64}))
        self.assertNotIn('native END_PRINT before hook',self.logs)

    def test_wrong_token_cannot_trigger_native_end(self):
        self.prepared()
        with self.assertRaisesRegex(RuntimeError,'Untrusted'):
            self.addon.cmd_success_end(DummyGcmd({'TOKEN':'9'*64}))
        self.assertEqual(self.logs.count('native END_PRINT before hook'),0)

    def test_camera_timeout_returns_normal_end_and_reports_not_run(self):
        self.prepared()
        self.gate.temp=220.
        self.addon.cooling_wait_seconds=1.
        self.addon.cmd_success_end(DummyGcmd({'TOKEN':'b'*64}))
        self.assertEqual(self.addon._last_result['status'],'NOT_RUN')
        self.assertEqual(self.logs.count('native END_PRINT after hook'),1)

    def test_after_end_original_wrapper_is_automatically_disarmed(self):
        self.prepared()
        self.addon.cmd_success_end(DummyGcmd({'TOKEN':'b'*64}))
        self.assertFalse(self.addon._end_active)
        self.assertIsNone(self.addon._start_motor_signature)
        self.assertEqual(self.logs.count('native END_PRINT after hook'),1)

    def test_unguarded_hook_runs_only_original(self):
        self.addon.cmd_end_hook(DummyGcmd())
        self.assertEqual(self.logs,['native original hook'])

    def test_failure_to_bind_fresh_print_prevents_print_start(self):
        self.arm()
        self.addon.accept_prepared_print(
            stage_name=self.sd.file,output_sha256='a'*64,
            seal={'stage_name':self.sd.file,
                  'final_postprint_sha256':'a'*64,
                  'postprint_terminal_nonce':'b'*64,
                  'verified_fingerprint':[1,2,3,4,5]},
            fingerprint=[1,2,3,4,5],original='original.gcode')
        self.sd.active=True
        self.gate.printstate='printing'
        self.gate._protected_session={'phase':'INVALID'}
        with self.assertRaisesRegex(RuntimeError,'start binding failed'):
            self.gcode.ready_gcode_handlers['AUTOXY_PRINT_FINISH_GATE'](
                DummyGcmd())


if __name__=='__main__':unittest.main()
