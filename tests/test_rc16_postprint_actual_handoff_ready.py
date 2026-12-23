"""Exercise actual RC16 handoff.on_ready + postprint addon Klipper startup.

Unlike earlier fake-gate boundary tests, this executes the full source
handoff.on_ready() with temporary filesystem registry and a mock RatOS virtual
SD object, including its native command replacements and SD/resume guards.
No printer, camera, real G-code, or network activity.
"""
from pathlib import Path
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from auto_xy_postprint_rc16 import AutoXYPostprintRC16
from auto_xy_ratos_handoff_rc16_postprint import AutoXYRC16Handoff


class Dispatch:
    def __init__(self):
        self.ready_gcode_handlers={}
        self.gcode_handlers=self.ready_gcode_handlers
        self.calls=[]
        for cmd in ('SDCARD_PRINT_FILE_BASE','PROCESS_GCODE_FILE',
                    'M23','M26','M24','AUTOXY_PRINT_FINISH_GATE',
                    '_USER_END_PRINT_PARK','CANCEL_PRINT','END_PRINT'):
            self.register_command(cmd,self.native(cmd))
    def native(self,name):
        def handler(gcmd):self.calls.append(name)
        return handler
    def register_command(self,name,callback,desc=None):
        old=self.ready_gcode_handlers.get(name)
        if callback is None:self.ready_gcode_handlers.pop(name,None)
        else:self.ready_gcode_handlers[name]=callback
        return old


class Reactor:
    NEVER=99999999.0
    def monotonic(self):return 10.0
    def register_timer(self,callback,time):return object()


class Sd:
    def __init__(self):self.events=[]
    def cmd_SDCARD_PRINT_FILE(self,gcmd):self.events.append('native_sd')
    def do_resume(self):self.events.append('native_resume')


class RatOS:
    def __init__(self):
        self.v_sd=Sd()
        self.sdcard_dirname='/nonexistent-private-test'
    def process_gcode_file(self):pass


class Gate:
    protected_print_enabled=True


class Config:
    def __init__(self,printer,worker,registry,kind):
        self.printer=printer
        self.worker=worker
        self.registry=registry
        self.kind=kind
    def get_printer(self):return self.printer
    def get(self,name,default=None):
        return {'worker':str(self.worker),
                'registry_directory':str(self.registry)}.get(name,default)
    def getboolean(self,name,default=False):
        if name=='retention_enabled':return False
        return True
    def getint(self,name,default,**kw):return default
    def getfloat(self,name,default,**kw):return default


class Printer:
    def __init__(self):
        self.gcode=Dispatch()
        self.ratos=RatOS()
        self.gate=Gate()
        self.reactor=Reactor()
        self.handoff=None
        self.postprint=None
        self.events={}
    def get_reactor(self):return self.reactor
    def lookup_object(self,name,default=None):
        return {'gcode':self.gcode,'ratos':self.ratos,'auto_xy_gate':self.gate,
                'auto_xy_ratos_handoff_rc16':self.handoff,
                'auto_xy_postprint_rc16':self.postprint}.get(name,default)
    def register_event_handler(self,name,callback):
        self.events.setdefault(name,[]).append(callback)
    def config_error(self,msg):return RuntimeError(msg)


class CompleteReadyOrderTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d=Path(self.tmp.name)
        self.worker=d/'worker.py'
        self.worker.write_text('print("simulated")')
        self.registry=d/'registry'
        self.p=Printer()
        self.p.handoff=AutoXYRC16Handoff(
            Config(self.p,self.worker,self.registry,'handoff'))
        self.p.postprint=AutoXYPostprintRC16(
            Config(self.p,self.worker,self.registry,'addon'))
        self.native_end=self.p.gcode.ready_gcode_handlers['END_PRINT']
        self.native_finish=self.p.gcode.ready_gcode_handlers['AUTOXY_PRINT_FINISH_GATE']
        self.native_cancel=self.p.gcode.ready_gcode_handlers['CANCEL_PRINT']

    def test_actual_handoff_ready_before_optional_addon(self):
        self.p.handoff.on_ready()
        self.assertTrue(self.p.handoff.get_status(0)['sd_api_guarded'])
        self.assertTrue(self.p.handoff.get_status(0)['resume_api_guarded'])
        self.assertFalse(self.p.postprint._hook_installed)
        self.p.postprint._on_ready()
        self.assertTrue(self.p.postprint._hook_installed)
        self.assertTrue(self.p.postprint._cancel_interceptor.healthy())
        self.assertIs(self.p.gcode.ready_gcode_handlers['END_PRINT'],self.native_end)
        self.assertEqual(self.p.postprint.get_status(0)['ready_phase'],'HANDLERS_ARMED')

    def test_actual_addon_ready_before_handoff_does_not_touch_gcode(self):
        self.p.postprint._on_ready()
        self.assertFalse(self.p.postprint._hook_installed)
        self.assertIs(self.p.gcode.ready_gcode_handlers['CANCEL_PRINT'],
                      self.native_cancel)
        self.assertIs(self.p.gcode.ready_gcode_handlers['AUTOXY_PRINT_FINISH_GATE'],
                      self.native_finish)
        self.p.handoff.on_ready()
        self.assertTrue(self.p.handoff.get_status(0)['armed'])
        self.assertTrue(self.p.handoff.get_status(0)['sd_api_guarded'])
        self.assertTrue(self.p.handoff.get_status(0)['resume_api_guarded'])
        self.assertTrue(self.p.postprint._cancel_interceptor.healthy())
        self.assertEqual(self.p.postprint.get_status(0)['ready_phase'],'HANDLERS_ARMED')

    def test_missing_original_process_handler_does_not_activate_extra(self):
        self.p.postprint._on_ready()
        self.p.gcode.register_command('PROCESS_GCODE_FILE',None)
        with self.assertRaisesRegex(RuntimeError,'Native RatOS PROCESS_GCODE_FILE'):
            self.p.handoff.on_ready()
        self.assertFalse(self.p.handoff.installed)
        self.assertFalse(self.p.postprint._hook_installed)
        self.assertIs(self.p.gcode.ready_gcode_handlers['CANCEL_PRINT'],
                      self.native_cancel)
        self.assertIs(self.p.gcode.ready_gcode_handlers['AUTOXY_PRINT_FINISH_GATE'],
                      self.native_finish)

    def test_missing_retention_guard_before_activation_no_extra_install(self):
        # Model a missing worker executable: on_ready fails before touching
        # command ownership, even if addon has already received ready event.
        self.worker.unlink()
        self.p.postprint._on_ready()
        with self.assertRaisesRegex(RuntimeError,'RC16 worker not installed'):
            self.p.handoff.on_ready()
        self.assertFalse(self.p.postprint._hook_installed)
        self.assertFalse(self.p.handoff.installed)
        self.assertIs(self.p.gcode.ready_gcode_handlers['END_PRINT'],
                      self.native_end)

    def test_no_postprint_installed_does_not_affect_existing_armed_handoff(self):
        self.p.postprint=None
        self.p.handoff.on_ready()
        self.assertTrue(self.p.handoff.get_status(0)['sd_api_guarded'])
        self.assertTrue(self.p.handoff.get_status(0)['resume_api_guarded'])
        self.assertFalse(self.p.handoff._postprint)
        self.assertIs(self.p.gcode.ready_gcode_handlers['END_PRINT'],
                      self.native_end)
        self.assertIs(self.p.gcode.ready_gcode_handlers['CANCEL_PRINT'],
                      self.native_cancel)


if __name__=='__main__':
    unittest.main()
