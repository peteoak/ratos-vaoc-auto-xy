"""Source-only Klipper ready-order and hook ownership regression for postprint.

A faithful synchronous G-code command dispatch fake exercises actual
AutoXYPostprintRC16._on_ready / on_protected_handoff_armed, not a mocked
postprint hook activation. Native END_PRINT and protected FINISH_GATE stay
under their original ownership unless both safe ready phases have completed.
No printer/API, camera motion, or service restart is used.
"""
import ast
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from auto_xy_postprint_rc16 import AutoXYPostprintRC16, PostprintRefusal


class Gcmd:
    def __init__(self):self.messages=[]
    def respond_info(self,message):self.messages.append(message)


class Dispatch:
    """Models Klipper register_command(name,None)->previous handler."""
    def __init__(self):
        self.ready_gcode_handlers={}
        self.gcode_handlers=self.ready_gcode_handlers
        self.calls=[]
        self.fail_on=None
        for name in ['_USER_END_PRINT_PARK','AUTOXY_PRINT_FINISH_GATE',
                     'CANCEL_PRINT','END_PRINT']:
            self.register_command(name,self.make_native(name))

    def make_native(self,name):
        def callback(gcmd):
            self.calls.append(name)
            return name
        return callback

    def register_command(self,name,fn,desc=None):
        current=self.ready_gcode_handlers.get(name)
        if fn is not None and name==self.fail_on:
            raise RuntimeError('Klipper rejected handler registration')
        if fn is None:self.ready_gcode_handlers.pop(name,None)
        else:self.ready_gcode_handlers[name]=fn
        return current


class Reactor:
    def monotonic(self):return 0.


class Handoff:
    def __init__(self):
        self.installed=False
        self._postprint=None
        self.busy=False


class Gate:
    protected_print_enabled=True


class Printer:
    def __init__(self,gcode,handoff,gate):
        self.objects={'gcode':gcode,'auto_xy_ratos_handoff_rc16':handoff,
                      'auto_xy_gate':gate}
        self.events={}
        self.reactor=Reactor()
    def lookup_object(self,name,default=None):return self.objects.get(name,default)
    def get_reactor(self):return self.reactor
    def register_event_handler(self,event,fn):
        self.events.setdefault(event,[]).append(fn)


class Config:
    def __init__(self,printer):self.printer=printer
    def get_printer(self):return self.printer
    def getboolean(self,key,default=False):return True if key=='enabled' else default
    def getfloat(self,key,default,**kw):return default


class StartupOrderTests(unittest.TestCase):
    def setUp(self):
        self.gcode=Dispatch()
        self.handoff=Handoff()
        self.gate=Gate()
        self.printer=Printer(self.gcode,self.handoff,self.gate)
        self.original={name:self.gcode.ready_gcode_handlers[name]
                       for name in ('_USER_END_PRINT_PARK',
                                    'AUTOXY_PRINT_FINISH_GATE','CANCEL_PRINT',
                                    'END_PRINT')}
        self.addon=AutoXYPostprintRC16(Config(self.printer))
        self.handoff._postprint=self.addon

    def handoff_ready(self):
        # Mimics the actual handoff's final two source lines on_ready:
        # it must have completed all protected handler and SD API checks
        # before this notification.
        self.handoff.installed=True
        self.addon.on_protected_handoff_armed()

    def test_addon_ready_first_defers_all_hooks_until_original_guards_active(self):
        self.printer.events['klippy:ready'][0]()
        self.assertFalse(self.addon._hook_installed)
        self.assertEqual(self.addon.get_status(0)['ready_phase'],
                         'WAITING_FOR_PROTECTED_HANDOFF_READY')
        for name,value in self.original.items():
            self.assertIs(self.gcode.ready_gcode_handlers[name],value)
        self.handoff_ready()
        self.assertTrue(self.addon._hook_installed)
        self.assertEqual(self.addon.get_status(0)['ready_phase'],'HANDLERS_ARMED')
        self.assertTrue(self.addon._cancel_interceptor.healthy())
        self.addon.cmd_end_hook(Gcmd())
        self.assertEqual(self.gcode.calls,['_USER_END_PRINT_PARK'])

    def test_handoff_ready_first_does_not_install_before_own_ready_event(self):
        self.handoff_ready()
        self.assertFalse(self.addon._hook_installed)
        for name,value in self.original.items():
            self.assertIs(self.gcode.ready_gcode_handlers[name],value)
        self.printer.events['klippy:ready'][0]()
        self.assertTrue(self.addon._hook_installed)
        self.assertTrue(self.addon._cancel_interceptor.healthy())

    def test_duplicate_ready_notifications_are_idempotent(self):
        self.handoff_ready()
        self.addon._on_ready()
        owners=dict(self.gcode.ready_gcode_handlers)
        self.addon._on_ready()
        self.addon.on_protected_handoff_armed()
        for name in owners:self.assertIs(self.gcode.ready_gcode_handlers[name],
                                        owners[name])
        self.addon.cmd_end_hook(Gcmd())
        self.assertEqual(self.gcode.calls,['_USER_END_PRINT_PARK'])

    def test_wrong_handoff_binding_refused_before_stealing_any_hook(self):
        self.handoff.installed=True
        self.handoff._postprint=object()
        with self.assertRaisesRegex(PostprintRefusal,'not bound'):
            self.addon._on_ready()
        for name,value in self.original.items():
            self.assertIs(self.gcode.ready_gcode_handlers[name],value)

    def test_missing_native_finish_gate_rolls_back_first_native_hook(self):
        self.gcode.register_command('AUTOXY_PRINT_FINISH_GATE',None)
        self.handoff.installed=True
        with self.assertRaisesRegex(PostprintRefusal,
                                    'Native RatOS/AutoXY hook missing'):
            self.addon._on_ready()
        self.assertIs(self.gcode.ready_gcode_handlers['_USER_END_PRINT_PARK'],
                      self.original['_USER_END_PRINT_PARK'])
        self.assertIs(self.gcode.ready_gcode_handlers['CANCEL_PRINT'],
                      self.original['CANCEL_PRINT'])
        self.assertFalse(self.addon._hook_installed)
        self.assertEqual(self.addon._ready_phase,'HOOK_REGISTRATION_REFUSED')

    def test_error_registering_second_hook_restores_original_owner(self):
        self.gcode.fail_on='AUTOXY_PRINT_FINISH_GATE'
        self.handoff.installed=True
        with self.assertRaisesRegex(RuntimeError,
                                    'Klipper rejected handler registration'):
            self.addon._on_ready()
        for name,value in self.original.items():
            self.assertIs(self.gcode.ready_gcode_handlers[name],value)
        self.assertFalse(self.addon._hook_installed)

    def test_cancel_table_mismatch_refuses_and_restores_previous_handlers(self):
        self.gcode.gcode_handlers={}
        self.handoff.installed=True
        with self.assertRaisesRegex(Exception,'dispatch handlers'):
            self.addon._on_ready()
        for name,value in self.original.items():
            self.assertIs(self.gcode.ready_gcode_handlers[name],value)

    def test_failure_previously_did_not_break_unrelated_native_end(self):
        self.gcode.fail_on='AUTOXY_PRINT_FINISH_GATE'
        self.handoff.installed=True
        with self.assertRaises(RuntimeError):self.addon._on_ready()
        self.gcode.ready_gcode_handlers['END_PRINT'](Gcmd())
        self.assertEqual(self.gcode.calls,['END_PRINT'])
        self.assertFalse(self.addon.session.status()['next_print_armed'])

    def test_no_handoff_silently_ready_never_authorizes_movement(self):
        self.addon._on_ready()
        self.assertFalse(self.addon._hook_installed)
        self.assertFalse(self.addon.wants_next_print())
        self.assertEqual(self.gcode.calls,[])

    def test_python39_source_and_actual_callback_presence_in_handoff(self):
        for path in ('src/auto_xy_postprint_rc16.py',
                     'src/auto_xy_ratos_handoff_rc16_postprint.py'):
            ast.parse((ROOT/path).read_text(encoding='utf-8'),
                      feature_version=(3,9))
        source=(ROOT/'src/auto_xy_ratos_handoff_rc16_postprint.py').read_text()
        last=source.find('self.installed = True')
        self.assertGreaterEqual(last,0)
        self.assertLess(last,source.find(
            'self._postprint.on_protected_handoff_armed()',last))


if __name__=='__main__':
    unittest.main()
