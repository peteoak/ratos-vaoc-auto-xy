"""Standalone no-offset-write carriage repeatability: fake Klipper/offline tests.

Exercises both source-pinned original and preserved-recovery controller variants.
No real Gcode, images, saved nozzle offset or printer movement occurs in tests.
"""
import ast
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest
ROOT=Path(__file__).resolve().parents[1]
SRC=('auto_xy_gate_rc16_repeatability_no_write.py',
     'auto_xy_gate_rc16_recovery_repeatability_no_write.py')

class FakeClock:
    def __init__(self):self.t=100.
    def monotonic(self):return self.t
    def pause(self,t):self.t=t;return t

class FakeCmd:
    def __init__(self,**values):self.values=values;self.messages=[]
    def get(self,name,default=None):return self.values.get(name,default)
    def error(self,text):return ValueError(text)
    def respond_info(self,text):self.messages.append(text)

class NoWriteRepeatability(unittest.TestCase):
    def gate(self,name):
        spec=importlib.util.spec_from_file_location(
            'gate_repetitive_'+name,ROOT/'src'/name)
        m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
        x=m.AutoXYGate.__new__(m.AutoXYGate)
        x.reactor=FakeClock()
        x.thermal_band=2.
        x.thermal_stable_seconds=5.
        x.thermal_wait_seconds=300.
        x.camera_temp_pair_tolerance=2.
        x.max_camera_nozzle_temp=155.
        x.max_camera_target_temp=150.
        x._endurance_request=None
        x._repeatability_no_write=False
        x._repeatability_reference=None
        x._protected_inside_gate=False
        x._retry_precommitted=False
        x._retry_context=None
        x.busy=False
        x.settling_path='original'
        x.selected_thermal_mode=lambda:'fixed'
        x.selected_thermal_values=lambda mode:[125.,125.]
        x.flag=lambda key:False
        x.sts=lambda key: (
            {'state':'standby'} if key=='print_stats'
            else {'homed_axes':'xyz'} if key=='toolhead'
            else {'is_started':False} if key=='gcode_macro _VAOC'
            else {})
        x.virtual_sd_active=lambda:False
        x.ensure_commissioned=lambda g:None
        x.check_camera_temps=lambda:{
            'extruder':{'temperature':124.7,'target':125.},
            'extruder1':{'temperature':125.2,'target':125.}}
        calls=[]
        def old_endurance(cmd):
            calls.append(('called',x._repeatability_no_write,
                          x._repeatability_reference,
                          cmd.get('TOOL_CHANGES'),cmd.get('DRIFT_LIMIT')))
            return 'SIMULATED_SUCCESS'
        x.cmd_AUTO_XY_ENDURANCE_RUN=old_endurance
        return x,calls

    def test_no_write_command_reuses_existing_endurance_without_adjusting_offsets(self):
        for name in SRC:
            with self.subTest(name=name):
                gate,calls=self.gate(name)
                gcmd=FakeCmd(ACK='1',TOOL_CHANGES='20')
                result=gate.cmd_AUTO_XY_REPEATABILITY_TEST(gcmd)
                self.assertEqual(result,'SIMULATED_SUCCESS')
                self.assertEqual(len(calls),1)
                self.assertTrue(calls[0][1])
                self.assertEqual(calls[0][2]['actual_c'],[124.7,125.2])
                self.assertEqual(calls[0][3],'20')
                self.assertEqual(calls[0][4],'0.05')
                self.assertFalse(gate._repeatability_no_write)
                self.assertIsNone(gate._repeatability_reference)
                self.assertGreaterEqual(gate.reactor.monotonic(),105.)
                self.assertIn('NO-WRITE',gcmd.messages[0])

    def test_explicit_ack_and_even_count_required_before_motion(self):
        for name in SRC:
            for kwargs in ({'TOOL_CHANGES':'20'},
                           {'ACK':'1','TOOL_CHANGES':'3'},
                           {'ACK':'1','TOOL_CHANGES':'42'},
                           {'ACK':'1','TOOL_CHANGES':'abc'}):
                with self.subTest(name=name,kwargs=kwargs):
                    gate,calls=self.gate(name)
                    with self.assertRaises(ValueError):
                        gate.cmd_AUTO_XY_REPEATABILITY_TEST(FakeCmd(**kwargs))
                    self.assertEqual(calls,[])

    def test_prerequisites_failing_keep_offset_safeguards_unmodified(self):
        for name in SRC:
            for problem in ('unhomed','printing','vaoc','fault','camera_temp',
                            'changed_fixed_target','different_tool_temps'):
                with self.subTest(name=name,problem=problem):
                    gate,calls=self.gate(name)
                    if problem=='unhomed':
                        gate.sts=lambda key:({'homed_axes':''} if key=='toolhead'
                             else {'state':'standby'} if key=='print_stats'
                             else {'is_started':False})
                    if problem=='printing':
                        gate.virtual_sd_active=lambda:True
                    if problem=='vaoc':
                        gate.sts=lambda key:({'is_started':True}
                              if key=='gcode_macro _VAOC'
                              else {'homed_axes':'xyz'} if key=='toolhead'
                              else {'state':'standby'})
                    if problem=='fault':
                        gate.flag=lambda key: key=='auto_xy_v2_fault'
                    if problem=='camera_temp':
                        gate.check_camera_temps=lambda:{
                            'extruder':{'temperature':163.,'target':125.},
                            'extruder1':{'temperature':125.,'target':125.}}
                    if problem=='changed_fixed_target':
                        gate.check_camera_temps=lambda:{
                            'extruder':{'temperature':118.,'target':118.},
                            'extruder1':{'temperature':118.,'target':118.}}
                    if problem=='different_tool_temps':
                        gate.check_camera_temps=lambda:{
                            'extruder':{'temperature':124.,'target':125.},
                            'extruder1':{'temperature':130.,'target':130.}}
                    with self.assertRaises(Exception):
                        gate.cmd_AUTO_XY_REPEATABILITY_TEST(FakeCmd(ACK='1'))
                    self.assertEqual(calls,[])
                    self.assertFalse(gate._repeatability_no_write)

    def test_error_during_original_endurance_resets_local_no_write_flag(self):
        for name in SRC:
            gate,calls=self.gate(name)
            gate.cmd_AUTO_XY_ENDURANCE_RUN=lambda g:(_ for _ in ()).throw(
                ValueError('simulated abort'))
            with self.assertRaisesRegex(ValueError,'simulated abort'):
                gate.cmd_AUTO_XY_REPEATABILITY_TEST(FakeCmd(ACK='1'))
            self.assertFalse(gate._repeatability_no_write)
            self.assertIsNone(gate._repeatability_reference)

    def test_ast_has_no_offset_write_in_test_entrypoint_and_measure_only_route(self):
        for name in SRC:
            with self.subTest(name=name):
                tree=ast.parse((ROOT/'src'/name).read_text(),
                               feature_version=(3,9))
                cls=next(x for x in tree.body if isinstance(x,ast.ClassDef)
                         and x.name=='AutoXYGate')
                funcs={x.name:x for x in cls.body
                       if isinstance(x,ast.FunctionDef)}
                self.assertIn('cmd_AUTO_XY_REPEATABILITY_TEST',funcs)
                source=(ROOT/'src'/name).read_text()
                self.assertIn("or self._repeatability_no_write",source)
                self.assertIn("'no_offset_correction':bool(self._repeatability_no_write)",source)
                test=funcs['cmd_AUTO_XY_REPEATABILITY_TEST']
                calls=[c.func.attr for c in ast.walk(test) if
                       isinstance(c,ast.Call) and isinstance(c.func,ast.Attribute)]
                for forbidden in ('apply','_VAOC_SET_TOOL','save_variables',
                                  'move','select','run_gcode','run_script_from_command'):
                    self.assertNotIn(forbidden,calls)
                self.assertIn('cmd_AUTO_XY_ENDURANCE_RUN',calls)

if __name__=='__main__':unittest.main()
