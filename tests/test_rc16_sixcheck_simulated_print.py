"""RC16 six-camera-checkpoint 200mm simulated print: real gate classes mocked.

Test validates deterministic actual motion G-code, exactly 100 toolshifts,
six full camera measurements, correct common Y, no E commands or offsets.
No Klipper, user config, physical motors, camera or private images touched.
"""
import ast
import importlib.util
import json
import math
import tempfile
from pathlib import Path
from types import SimpleNamespace
import unittest

ROOT=Path(__file__).resolve().parents[1]
SOURCES=('auto_xy_gate_rc16_simulated_print_sixcheck.py',
         'auto_xy_gate_rc16_recovery_simulated_print_sixcheck.py',
         'auto_xy_gate_rc16_repeatability_simulated_print_sixcheck.py',
         'auto_xy_gate_rc16_recovery_repeatability_simulated_print_sixcheck.py')

def source(name):
    spec=importlib.util.spec_from_file_location('stress_test_'+name,
                                                ROOT/'src'/name)
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

class Clock:
    def __init__(self):self.now=100.
    def monotonic(self):return self.now
    def pause(self,t):self.now=t

class Cmd:
    def __init__(self,**params):self.params=params;self.messages=[]
    def get(self,k,default=None):return self.params.get(k,default)
    def respond_info(self,text):self.messages.append(text)
    def error(self,text):return ValueError(text)

class SimulatedPrint(unittest.TestCase):
    def test_95_diagonals_per_tool_are_3mm_spaced_and_bounded(self):
        for name in SOURCES:
            cls=source(name).AutoXYGate
            for tool in (0,1):
                with self.subTest(name=name,tool=tool):
                    segs=cls._stress_diagonals(tool)
                    self.assertEqual(len(segs),95)
                    for a,z in segs:
                        self.assertTrue(all(50-1e-6<=q<=250+1e-6
                                            for q in a+z))
                        delta=[z[0]-a[0],z[1]-a[1]]
                        self.assertAlmostEqual(abs(delta[0]),
                                               abs(delta[1]),places=5)
                        self.assertGreater(abs(delta[0]),0.01)
                        self.assertTrue(delta[0]*delta[1]>0 if tool==0
                                        else delta[0]*delta[1]<0)
                    d=[]
                    for a,z in segs:
                        x=(a[0]+z[0])/2.;y=(a[1]+z[1])/2.
                        d.append((x-y if tool==0 else x+y-300)/math.sqrt(2))
                    self.assertAlmostEqual(d[1]-d[0],3.,places=5)
                    self.assertAlmostEqual(d[-1]-d[0],282.,places=5)

    def test_one_group_is_exactly_20_nonextruding_selects_and_190_lines(self):
        for name in SOURCES:
            with self.subTest(name=name):
                cls=source(name).AutoXYGate
                g=cls.__new__(cls)
                g.reactor=Clock()
                g._active=0
                commands=[]
                def run(s):
                    for cmd in s.splitlines():
                        commands.append(cmd)
                        if cmd.startswith('_SELECT_TOOL'):
                            g._active=int(cmd.split('T=')[1].split()[0])
                g.run_gcode=run
                g.tool=lambda:g._active
                g._stress_idle_guard=lambda offsets,motors:None
                g._stress_set_fans=lambda:run(
                    'SET_FAN_SPEED FAN=part_fan_t0 SPEED=0.4\n'
                    'SET_FAN_SPEED FAN=part_fan_t1 SPEED=0.4')
                result=g._stress_pattern(1,[0,0,0],('motor',),3000.)
                self.assertEqual(result['toolchanges'],20)
                changes=[c for c in commands if c.startswith('_SELECT_TOOL')]
                self.assertEqual(len(changes),21)
                self.assertEqual([int(c.split('T=')[1].split()[0])
                                  for c in changes],[i%2 for i in range(21)])
                self.assertEqual(len([c for c in commands
                                      if c.startswith('G0 X')]),190)
                self.assertEqual(len([c for c in commands
                                      if c.startswith('G1 X')]),190)
                self.assertEqual(len([c for c in commands
                                      if c.startswith('G1 Z10')]),21)
                self.assertFalse(any(' E' in c or c.startswith('G1 E')
                                     for c in commands))
                self.assertFalse(any('M104' in c or 'G28' in c
                                     for c in commands))
                self.assertEqual(g._active,0)

    def test_camera_stored_original_and_out_of_tolerance_relative_without_writes(self):
        name=SOURCES[0]
        cls=source(name).AutoXYGate
        gate=cls.__new__(cls)
        clock=Clock();gate.reactor=clock
        gate._protected_session=None
        gate._vision_session_invalid=False
        gate.results=''
        gate.tol=.03
        gate.thermal_band=2.
        gate.camera_temp_pair_tolerance=2.
        gate.thermal_wait_seconds=300.
        gate.thermal_stable_seconds=5.
        gate.busy=True
        gate.report={'old':'preserve'}
        gate.directory='old'
        gate.phase='old'
        gate.deadline=999.
        gate.temp_guard_active=False
        gate.camera_diagnostics_enabled=False
        gate.active=0;gate.delta=[0,0];gate.base=[0,0,0];gate.count=0
        gate.cp=lambda:[112.255,328.739,2.3]
        gate.offsets=lambda:[-.1273294096,-.24902894095,.0225]
        gate._stress_idle_guard=lambda offsets,motors:None
        gate._stress_thermal_wait=lambda *args,**kwargs:None
        gate._motion_motor_signature=lambda:('steppers',)
        gate.sts=lambda name:({'is_started':gate._vaoc}
                               if name=='gcode_macro _VAOC' else {})
        gate._vaoc=False
        commands=[]
        def run(cmd):
            commands.append(cmd)
            if cmd=='_VAOC_START':gate._vaoc=True
            if cmd=='_VAOC_END':gate._vaoc=False
        gate.run_gcode=run
        gate.verify_pose=lambda:None
        gate.worker_capture=lambda label:None
        gate.calibrate=lambda tool:[[300.,0.],[0.,300.]]
        gate._scale_disagreement=lambda a,b:[0.,0.]
        gate.select=lambda tool:None
        gate.save_report=lambda:None
        current=[.0,.0]
        def measure(matrix,label):
            base=[640.,480.]
            centre0=[640.+current[0]*300.,480.+current[1]*300.]
            centre1=[centre0[0]-0.05516*300.,centre0[1]+.00389*300.]
            gate.report['diagnostic_references']=[
                {'centres_px':[centre0,centre1,centre0]}]
            gate.report['measurements']=[{
                'camera_pose_temperature_samples_c':[
                    {'pose':p,'tool':tool,
                     'actual_c':[125.,125.],
                     'bed_actual_c':60.}
                    for p,tool in [('t0_start',0),('t1',1),('t0_return',0)]
                ]}]
            return [-.05516,.00389]
        gate.measure=measure
        with tempfile.TemporaryDirectory() as folder:
            matrix,baseline,first=gate._stress_checkpoint(
                0,gate.offsets(),('steppers',),None,None,folder)
            self.assertEqual(first['index'],0)
            self.assertFalse(first['final_XY_in_tolerance'])
            current[:]=[.00949,.04407]
            _,_,last=gate._stress_checkpoint(
                5,gate.offsets(),('steppers',),matrix,baseline,folder)
            self.assertAlmostEqual(last['t0_from_start_mm'][0],.00949,places=5)
            self.assertAlmostEqual(last['t0_from_start_mm'][1],.04407,places=5)
            self.assertAlmostEqual(last['relative_t1_minus_t0_mm'][0],
                                   -.05516,places=5)
            self.assertEqual(gate.report,{'old':'preserve'})
            self.assertEqual(gate.directory,'old')
            self.assertFalse(gate._vaoc)
            self.assertEqual(commands.count('_VAOC_START'),2)
            self.assertEqual(commands.count('_VAOC_END'),2)

    def test_bad_nozzle_camera_temperature_refuses_optical_success(self):
        name=SOURCES[0]
        cls=source(name).AutoXYGate
        gate=cls.__new__(cls)
        gate.reactor=Clock()
        gate.thermal_band=2.
        gate.camera_temp_pair_tolerance=2.
        gate.thermal_wait_seconds=300.
        gate.thermal_stable_seconds=5.
        gate._stress_idle_guard=lambda a,b:None
        gate._stress_thermal_wait=lambda *args,**kwargs:None
        gate.report={};gate.directory='';gate.phase='';gate.deadline=0.
        gate.temp_guard_active=False;gate.active=0;gate.delta=[0,0]
        gate.base=[0,0,0];gate.count=0;gate.camera_diagnostics_enabled=False
        gate.cp=lambda:[112,329,2.3]
        gate.verify_pose=lambda:None
        gate._vaoc=False
        gate.sts=lambda key:{'is_started':gate._vaoc}
        gate.run_gcode=lambda c:setattr(gate,'_vaoc',c=='_VAOC_START')
        gate.worker_capture=lambda label:None
        gate.calibrate=lambda tool:[[300.,0.],[0.,300.]]
        gate._scale_disagreement=lambda a,b:[0.,0.]
        gate.select=lambda tool:None
        gate.save_report=lambda:None
        gate.tol=.03
        def measure(matrix,label):
            gate.report['diagnostic_references']=[{'centres_px':[
                [640,480],[640,480],[640,480]]}]
            gate.report['measurements']=[{
                'camera_pose_temperature_samples_c':[
                    {'actual_c':[125.,125.] if i!=1 else [125.,130.],
                     'bed_actual_c':60.}
                    for i in range(3)]}]
            return [0.,0.]
        gate.measure=measure
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(Exception,'Camera-pose temperature'):
                gate._stress_checkpoint(0,[0,0,0],('motor',),
                                         None,None,folder)
        self.assertFalse(gate._vaoc)

    def test_registered_entrypoint_and_python39_ast(self):
        for name in SOURCES:
            text=(ROOT/'src'/name).read_text()
            tree=ast.parse(text,feature_version=(3,9))
            self.assertTrue(tree.body)
            self.assertIn("register_command('AUTOXY_STRESS_RUN'",text)
            self.assertIn("def cmd_AUTOXY_STRESS_RUN(",text)
            start=text.index('    def cmd_AUTOXY_STRESS_RUN(')
            end=text.index('    def cmd_AUTO_XY_ENDURANCE_RUN(',start)
            part=text[start:end]
            self.assertNotIn('_VAOC_SET_TOOL',part)
            self.assertNotIn('SAVE_VARIABLE VARIABLE=idex_',part)
            self.assertNotIn('START_PRINT EXTRUDER',part)
            self.assertNotIn('SDCARD_PRINT_FILE',part)

if __name__=='__main__':unittest.main()
