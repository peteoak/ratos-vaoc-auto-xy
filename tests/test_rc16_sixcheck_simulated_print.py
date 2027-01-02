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
                g.gcode=SimpleNamespace(run_script_from_command=run)
                g.tool=lambda:g._active
                g._stress_idle_guard=lambda offsets,motors:None
                g._stress_thermal_motion_guard=lambda:None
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

    def test_mid_cycle_thermal_guard_refuses_drifting_nozzle_or_bed(self):
        for name in SOURCES:
            with self.subTest(name=name):
                gate=source(name).AutoXYGate.__new__(
                    source(name).AutoXYGate)
                gate.thermal_band=2.
                gate.camera_temp_pair_tolerance=2.
                states=[125.,125.]
                targets=[125.,125.]
                bed=[60.,60.]
                gate.check_camera_temps=lambda:{
                    'extruder':{'temperature':states[0],'target':targets[0]},
                    'extruder1':{'temperature':states[1],'target':targets[1]}}
                gate.sts=lambda x:({'temperature':bed[0],'target':bed[1]}
                                    if x=='heater_bed' else {})
                gate._stress_thermal_motion_guard()
                states[1]=129.0
                with self.assertRaisesRegex(Exception,'left the stable'):
                    gate._stress_thermal_motion_guard()
                states[1]=125.
                bed[0]=56.5
                with self.assertRaisesRegex(Exception,'left the stable'):
                    gate._stress_thermal_motion_guard()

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

            # This is the real owner-reported failure: standalone stress
            # command runs WITHOUT having called normal AUTO_XY_GATE, so
            # report and its related calibration fields do not exist.
            fields=('report','directory','phase','deadline',
                    'temp_guard_active','active','delta','base',
                    'count','camera_diagnostics_enabled',
                    '_diag_last_motion_completed_s',
                    '_diag_previous_snapshot_started_s',
                    '_scale_axis_baselines')
            for key in fields:
                if hasattr(gate,key):
                    delattr(gate,key)
            _,_,third=gate._stress_checkpoint(
                1,gate.offsets(),('steppers',),matrix,baseline,folder)
            self.assertEqual(third['index'],1)
            for key in fields:
                self.assertFalse(hasattr(gate,key),key)
            self.assertFalse(gate._vaoc)

            # Even a genuine camera exception must not leave invented
            # normal-gate state and must try native _VAOC_END.
            gate.measure=lambda m,label:(_ for _ in ()).throw(
                ValueError('simulated camera capture failure'))
            with self.assertRaisesRegex(ValueError,
                                        'simulated camera capture failure'):
                gate._stress_checkpoint(
                    2,gate.offsets(),('steppers',),matrix,baseline,folder)
            for key in fields:
                self.assertFalse(hasattr(gate,key),key)
            self.assertFalse(gate._vaoc)

    def test_real_camera_worker_path_first_capture_without_gate_session_attrs(self):
        """Reproduce BOTH real printer errors: self.report then self.count.

        Prior tests mocked worker_capture and could never catch the owner's
        second error. This calls the ACTUAL worker_capture method including
        count increment, photographic reply validation, diagnostic timeline,
        record persistence, and then native VAOC cleanup.
        """
        for name in SOURCES:
            with self.subTest(name=name),tempfile.TemporaryDirectory() as folder:
                gate=source(name).AutoXYGate.__new__(
                    source(name).AutoXYGate)
                gate.reactor=Clock()
                gate._stress_idle_guard=lambda *a:None
                gate._stress_thermal_wait=lambda *a,**kw:None
                gate.offsets=lambda:[-.1273294096,-.2490289409,.0225]
                gate.cp=lambda:[112.25,328.74,2.3]
                gate.verify_pose=lambda:None
                gate._vaoc=False
                gate.sts=lambda key:({'is_started':gate._vaoc}
                                      if key=='gcode_macro _VAOC' else {})
                def run(cmd):
                    if cmd=='_VAOC_START':gate._vaoc=True
                    elif cmd=='_VAOC_END':gate._vaoc=False
                gate.run_gcode=run
                gate.tool=lambda:0
                gate.ensure_ok=lambda:None
                gate.pause=lambda seconds:None
                gate.python='python3';gate.worker='/no/worker'
                gate.camera='http://localhost/no_camera'
                gate.roi='auto';gate.timeout=5.
                gate.settle=.01;gate.camera_pair_gap=.01
                gate.camera_detector_mode='legacy'
                gate.camera_worker_mode='persistent'
                gate.commissioned_detector_guard=False
                gate._commission_data=None
                capture_calls=[]
                def persistent(cmd,image):
                    capture_calls.append((gate.count,image))
                    return {'center_px':[640.,480.],'radius_px':46.,
                            'sha256':'a'*64,'timing_s':{'total':.02},
                            'snapshot_timeline_monotonic_s':{
                                'request_started':100.25}}
                gate._persistent_capture=persistent
                gate.save_report=lambda:None
                gate.calibrate=lambda tool:[[300.,0.],[0.,300.]]
                gate._scale_disagreement=lambda a,b:[0.,0.]
                gate.select=lambda tool:None
                def observe(matrix,label):
                    gate.report['diagnostic_references']=[
                        {'centres_px':[[640.,480.],[638.,481.],[640.,480.]]}]
                    gate.report['measurements']=[{
                        'camera_pose_temperature_samples_c':[
                            {'pose':pose,'tool':tool,
                             'actual_c':[125.,125.],
                             'bed_actual_c':60.}
                            for pose,tool in (('t0_start',0),
                                              ('t1',1),('t0_return',0))]}]
                    return [0.,0.]
                gate.measure=observe
                gate.thermal_wait_seconds=300.
                gate.thermal_stable_seconds=5.
                gate.thermal_band=2.
                gate.camera_temp_pair_tolerance=2.
                gate.tol=.03
                # Explicitly assert no preinitialized normal gate fields
                for attr in ('report','directory','count',
                             '_diag_last_motion_completed_s',
                             '_diag_previous_snapshot_started_s'):
                    self.assertFalse(hasattr(gate,attr))
                _,_,result=gate._stress_checkpoint(
                    0,gate.offsets(),('motor',),None,None,folder)
                self.assertEqual(result['index'],0)
                self.assertEqual(len(capture_calls),1)
                self.assertEqual(capture_calls[0][0],1)
                self.assertTrue(capture_calls[0][1].endswith(
                    '001_preflight_t0_attempt_1.jpg'))
                self.assertFalse(gate._vaoc)
                for attr in ('report','directory','count',
                             '_diag_last_motion_completed_s',
                             '_diag_previous_snapshot_started_s',
                             '_scale_axis_baselines'):
                    self.assertFalse(hasattr(gate,attr),attr)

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


    def test_full_five_cycles_six_measurements_and_original_state_recovery(self):
        for name in SOURCES:
            with self.subTest(name=name):
                cls=source(name).AutoXYGate
                g=cls.__new__(cls)
                g.printer=SimpleNamespace(get_state_message=lambda:(None,'ready'))
                g.reactor=Clock()
                g._protected_session=None;g._vision_session_invalid=False
                g._retry_context=None;g._retry_precommitted=False
                g._protected_inside_gate=False;g._endurance_request=None
                g.busy=False;g.settling_path='original'
                g.flag=lambda name:False
                g.enabled=lambda:True
                g.thermal_band=2.;g.camera_temp_pair_tolerance=2.
                g.thermal_stable_seconds=5.;g.thermal_wait_seconds=300.
                g.max_camera_nozzle_temp=155.;g.max_camera_target_temp=150.
                offsets=[-.127329409629779,-.24902894095742162,.0225]
                g.offsets=lambda:list(offsets)
                g._motion_motor_signature=lambda:('all-enabled',)
                g.virtual_sd_active=lambda:False
                g.sts=lambda name:(
                    {'state':'complete'} if name=='print_stats'
                    else {'is_printing_gcode':False} if name=='gcode_macro START_PRINT'
                    else {'carriage_1':'inactive'} if name=='dual_carriage'
                    else {'printable_x_max':300.,'printable_y_max':300.}
                         if name=='gcode_macro RatOS'
                    else {'homed_axes':'xyz'} if name=='toolhead'
                    else {'is_started':False} if name=='gcode_macro _VAOC'
                    else {'target':0.,'temperature':60.} if name=='heater_bed'
                    else {})
                g.ensure_commissioned=lambda gcmd:None
                g.selected_thermal_mode=lambda:'fixed'
                g.selected_thermal_values=lambda mode:[125.,125.]
                g.nozzle_states=lambda:{
                    'extruder':{'temperature':125.,'target':125.},
                    'extruder1':{'temperature':125.,'target':125.}}
                g.check_camera_temps=g.nozzle_states
                g.chamber_sensor_snapshot=lambda:{
                    'sensor':'temperature_sensor chamber_temp','actual_c':26.}
                recorded=[]
                g.run_gcode=lambda raw:recorded.append(raw)
                g._stress_thermal_wait=lambda *args,**kwargs:{
                    't0_actual_c':125.,'t1_actual_c':125.,
                    'bed_actual_c':60.,'chamber_air':{
                        'sensor':'temperature_sensor chamber_temp',
                        'actual_c':26.}}
                def fake_camera(index,offsets_arg,motors,matrix,baseline,root):
                    self.assertTrue(g.busy)
                    self.assertEqual(offsets_arg,offsets)
                    if matrix is None:matrix=[[300.,0.],[0.,300.]]
                    if baseline is None:baseline={
                        't0_px':[640.,480.],'t1_px':[642.,481.],
                        'camera_monotonic_s':g.reactor.monotonic()}
                    return matrix,baseline,{
                        'index':index,
                        't0_position_from_initial_t0_mm':[.001*index,.009*index],
                        't1_position_from_initial_t0_mm':[.007*index,.008*index],
                        'initial_t1_minus_t0_mm':[.006,.003],
                        'relative_t1_minus_t0_mm':[.006*index,.001*index],
                        'relative_change_from_start_mm':[.006*index,.001*index],
                        't0_from_start_mm':[.001*index,.009*index],
                        't1_from_start_mm':[.001*index,.008*index],
                        'alignment_in_tolerance':index<5,
                        'temperature_samples':[{},{
                            'actual_c':[125.,125.],
                            'bed_actual_c':60.,
                            'chamber_actual_c':26.,
                            'chamber_sensor':'temperature_sensor chamber_temp'
                        },{}],
                        'elapsed_from_initial_camera_s':300.*index}
                g._stress_checkpoint=fake_camera
                def fake_pattern(cycle,old,motors,deadline):
                    return {'cycle':cycle,'toolchanges':20,
                            'T0_lines':95,'T1_lines':95}
                g._stress_pattern=fake_pattern
                with tempfile.TemporaryDirectory() as folder:
                    g.results=folder
                    cmd=Cmd(ACK='1')
                    g.cmd_AUTOXY_STRESS_RUN(cmd)
                    tests=list(Path(folder).glob('*_simstress/simulation.json'))
                    self.assertEqual(len(tests),1)
                    report=json.loads(tests[0].read_text())
                    self.assertEqual(report['status'],'COMPLETE')
                    self.assertEqual(len(report['checkpoints']),6)
                    self.assertEqual(len(report['cycles']),5)
                    self.assertEqual(sum(c['toolchanges'] for c in report['cycles']),100)
                    self.assertFalse(report['print_authorized'])
                    self.assertFalse(report['stored_offsets_writes_authorized'])
                    self.assertTrue(report['original_offsets_still_equal'])
                    self.assertFalse(g.busy)
                    self.assertTrue(any('OUT_OF_TOLERANCE' in msg
                                        for msg in cmd.messages))
                    self.assertTrue(any('INITIAL T0' in msg
                                        and 'Time since initial VAOC' in msg
                                        for msg in cmd.messages))
                    self.assertFalse(any('G1 E' in cmd or
                                         'SAVE_VARIABLE VARIABLE=idex_' in cmd
                                         for cmd in recorded))
                    self.assertIn('M140 S60\nM104 T0 S125\nM104 T1 S125',
                                  recorded)
                    self.assertTrue(any(cmd=='M140 S0.00' for cmd in recorded))

    def test_unknown_printing_or_wrong_bed_refuses_preheat(self):
        cls=source(SOURCES[0]).AutoXYGate
        g=cls.__new__(cls)
        g.busy=False;g._endurance_request=None;g._retry_context=None
        g._retry_precommitted=False;g._protected_inside_gate=False
        g._vision_session_invalid=False;g.settling_path='original'
        g.ensure_commissioned=lambda g:None
        g.sts=lambda name:(
            {'state':'printing'} if name=='print_stats'
            else {'carriage_1':'inactive'} if name=='dual_carriage'
            else {'printable_x_max':300,'printable_y_max':300}
                 if name=='gcode_macro RatOS'
            else {'homed_axes':'xyz'} if name=='toolhead'
            else {'is_started':False} if name=='gcode_macro _VAOC'
            else {})
        g._motion_motor_signature=lambda:('all-enabled',)
        g.offsets=lambda:[0.,0.,0.]
        g.printer=SimpleNamespace(get_state_message=lambda:(None,'ready'))
        g.virtual_sd_active=lambda:False
        g.enabled=lambda:True;g.flag=lambda x:False
        g._protected_session=None
        sent=[];g.run_gcode=sent.append
        with self.assertRaises(Exception):
            g.cmd_AUTOXY_STRESS_RUN(Cmd(ACK='1'))
        self.assertEqual(sent,[])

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
