"""Synthetic Klipper/VAOC camera adapter tests (NO real printer motion).

FakeGate implements exactly the existing RC16 gate's invoked methods. Tests
verify the actual adapter sequence, error/report contracts, no SAVE_VARIABLE or
_VAOC_SET_TOOL, two independent T0/T1/T0 images, and state restoration.
"""
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location(
    'post_camera_adapter',ROOT/'src/auto_xy_postprint_measure_rc16_lab.py')
a=importlib.util.module_from_spec(spec)
spec.loader.exec_module(a)


class Clock:
    def __init__(self):self.elapsed=100.0
    def monotonic(self):
        self.elapsed+=0.90
        return self.elapsed


class Gate:
    def __init__(self,root):
        self.results=str(root)
        self.reactor=Clock()
        self.report={
            'mode':'PRINT','status':'CALIBRATED_AND_VAOC_EXITED',
            'final_error_mm':[.006,-.008],
            'camera_transform':[[298.,2.],[0.,-297.]],
            'final_offsets':[-.127329,-.249029,.0225],
            'started_at':'2026-12-22 10:00:00'}
        self.directory=str(root/'original_report')
        self.phase='IDLE'
        self.busy=False
        self.active=0
        self.delta=[0,0]
        self.count=0
        self.deadline=float('inf')
        self.temp_guard_active=False
        self.base=[150,50,50]
        self._vision_session_invalid=False
        self._motion_x_zero={}
        self._scale_axis_baselines={}
        self._commission_data={'tool0':{},'tool1':{}}
        self._protected_session={'phase':'FINISHING','invalid':False,
                                 'filename':'__AutoXY_RC16_supervised.gcode',
                                 'motor_signature':('stepper-set-001',)}
        self.protected_print_enabled=True
        self.runtime_offsets=[-.127329,-.249029,.0225]
        self.native_vaoc=False
        self.gcodes=[]
        self.writes=[]
        self.images=[]
        self.raise_on_measure=None
        self.nozzle_temp_ok=True
        self.printstate='printing'
        self.sd_active=True
        self.bad_homing=False
        self.saved_reports=[]
        self.motor_invalid=False
    def _motion_motor_signature(self):
        return None if self.motor_invalid or self.bad_homing else ('stepper-set-001',)
    def enabled(self):return True
    def offsets(self):return list(self.runtime_offsets)
    def flag(self,key):return False
    def sts(self,name):
        if name=='gcode_macro _VAOC':return {'is_started':self.native_vaoc}
        if name=='toolhead':return {'homed_axes':'' if self.bad_homing else 'xyz'}
        if name=='print_stats':return {
            'state':self.printstate,'filename':'__AutoXY_RC16_supervised.gcode'}
        raise KeyError(name)
    def virtual_sd_active(self):return self.sd_active
    def check_camera_temps(self):
        if not self.nozzle_temp_ok:raise RuntimeError('Hot camera not safe')
        return True
    def ensure_ok(self):
        if self._vision_session_invalid:raise RuntimeError('Motor disabled')
        self.check_camera_temps()
        if self.reactor.monotonic()>self.deadline:raise RuntimeError('Postprint watchdog timeout')
    def cp(self):return [150.,50.,50.]
    def verify_pose(self):
        self.ensure_ok()
        if not self.native_vaoc:raise RuntimeError('VAOC not active')
    def run_gcode(self,command):
        self.gcodes.append(command)
        if 'SAVE_VARIABLE' in command or 'SET_GCODE_OFFSET' in command or '_VAOC_SET_TOOL' in command:
            self.writes.append(command)
        if command=='_VAOC_START':
            self.native_vaoc=True
        elif command=='_VAOC_END':
            self.native_vaoc=False
    def select(self,tool):
        self.gcodes.append('select(%d)'%tool)
        self.active=tool
    def move(self,axis,target):
        self.gcodes.append('move(%s,%.3f)'%(axis,target))
        self.delta[0 if axis=='x' else 1]=target
    def measure(self,matrix,label):
        self.ensure_ok()
        if self.raise_on_measure==label:
            raise RuntimeError('Vision detection failed: nozzle obscured')
        index=1 if label.endswith('01') else 2
        # gate.measure() does two camera captures at every T0/T1/T0 stop.
        for tool,part in ((0,'t0_start'),(1,'t1'),(0,'t0_return')):
            self.active=tool
            for suffix in ('a','b'):
                # Real RC16 worker_capture checks ensure_ok per camera frame.
                self.ensure_ok()
                self.count+=1
                name='%03d_%s_%s_%s.jpg'%(self.count,label,part,suffix)
                data=('fresh camera jpeg %s/%s/%s'%(label,part,suffix)).encode()
                path=Path(self.directory)/name
                path.write_bytes(data)
                self.report['captures'].append({
                    'image':str(path),'sha256':hashlib.sha256(data).hexdigest(),
                    'label':label+'_'+part+'_'+suffix,'tool':tool})
                self.images.append(str(path))
        self.active=0
        return [(.011 if index==1 else .012),(-.009 if index==1 else -.010)]
    def save_report(self):
        output=Path(self.directory)/'report.json'
        output.write_text(json.dumps(self.report),encoding='utf-8')
        self.saved_reports.append(json.loads(output.read_text()))
    def save_report_best_effort(self):self.save_report()
    def _stop_vision_process(self):
        pass


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.g=Gate(Path(self.tmp.name))
        self.callbacks=0
        def guard():
            self.callbacks+=1
            if self.callbacks>30:raise RuntimeError('Guardian runaway')
        self.guard=guard
        self.snapshot={
            name:getattr(self.g,name) for name in a.REQUIRED_GATE_ATTRS}

    def execute(self):
        return a.execute_two_postprint_measurements(
            self.g,object(),self.guard)

    def state_restored(self):
        for name,prior in self.snapshot.items():
            self.assertEqual(getattr(self.g,name),prior,
                             'Original calibration runtime not restored: '+name)

    def test_real_adapter_calls_existing_vaoc_and_two_camera_measurements(self):
        r=self.execute()
        self.assertEqual(r['status'],'OBSERVED')
        self.assertEqual(r['readings_xy_mm'],[[.011,-.009],[.012,-.010]])
        self.assertEqual(r['capture_count'],12)
        self.assertGreater(self.callbacks,4)
        self.assertEqual(self.g.gcodes.count('_VAOC_START'),1)
        self.assertEqual(self.g.gcodes.count('_VAOC_END'),1)
        self.assertEqual(self.g.gcodes[-1],'_VAOC_END')
        self.assertEqual(self.g.writes,[])
        self.assertFalse(self.g.native_vaoc)
        self.assertFalse(r['offsets_modified'])
        self.assertFalse(r['commissioning_modified'])
        self.assertFalse(r['printer_print_authorized'])
        self.state_restored()
        self.assertEqual(self.g.report['mode'],'PRINT')
        postdir=Path(r['report_dir'])
        self.assertTrue(postdir.is_dir())
        report=json.loads((postdir/'report.json').read_text())
        self.assertEqual(report['status'],'POSTPRINT_OBSERVED_NO_OFFSET_CHANGE')
        self.assertEqual(len(report['captured_images']),12)
        self.assertEqual(report['baseline_xy_mm'],[.006,-.008])
        self.assertNotIn('write_intents',report)

    def test_evidence_contains_independent_t0_t1_pairs(self):
        result=self.execute()
        a1,a2=result['camera_capture_evidence']
        self.assertNotEqual(a1['t0_sha256'],a2['t0_sha256'])
        self.assertNotEqual(a1['t1_sha256'],a2['t1_sha256'])
        self.assertGreater(a2['completed_monotonic_s']-a1['completed_monotonic_s'],.25)
        self.assertEqual(len({a1['t0_sha256'],a1['t1_sha256'],
                              a2['t0_sha256'],a2['t1_sha256']}),4)

    def test_no_hot_nozzle_movement_even_with_owner_consent(self):
        self.g.nozzle_temp_ok=False
        with self.assertRaisesRegex(RuntimeError,'Hot camera not safe'):
            self.execute()
        self.assertEqual(self.g.gcodes,[])
        self.state_restored()

    def test_no_unhomed_or_inactive_virtual_sd_movement(self):
        for bad in ({'bad_homing':True},{'sd_active':False},
                    {'printstate':'cancelled'},
                    {'_vision_session_invalid':True}):
            self.g=Gate(Path(self.tmp.name))
            self.snapshot={name:getattr(self.g,name)
                           for name in a.REQUIRED_GATE_ATTRS}
            for key,value in bad.items():setattr(self.g,key,value)
            with self.assertRaises(a.PostPrintCameraRefused):
                self.execute()
            self.assertEqual(self.g.gcodes,[])

    def test_no_preprint_auto_alignment_measurement_refuses(self):
        self.g.report['final_error_mm']=None
        with self.assertRaises(a.PostPrintCameraRefused):
            self.execute()
        self.assertEqual(self.g.gcodes,[])

    def test_unprotected_or_manual_vaoc_recovery_cannot_run(self):
        self.g._protected_session['phase']='MANUAL_AUTHORIZED'
        with self.assertRaises(a.PostPrintCameraRefused):
            self.execute()
        self.assertEqual(self.g.gcodes,[])
        self.g._protected_session['phase']='FINISHING'
        self.g.protected_print_enabled=False
        with self.assertRaises(a.PostPrintCameraRefused):
            self.execute()

    def test_wrong_protected_file_cannot_trigger_postprint_motion(self):
        self.g._protected_session['filename']='old_generated_file.gcode'
        with self.assertRaisesRegex(a.PostPrintCameraRefused,'filename'):
            self.execute()
        self.assertEqual(self.g.gcodes,[])

    def test_changed_offsets_refuse_before_movement(self):
        self.g.runtime_offsets[0]+=0.004
        with self.assertRaisesRegex(a.PostPrintCameraRefused,'offsets changed'):
            self.execute()
        self.assertEqual(self.g.gcodes,[])

    def test_worker_failure_never_fakes_success(self):
        self.g.raise_on_measure='postprint_xy_02'
        r=self.execute()
        self.assertEqual(r['status'],'NOT_RUN')
        self.assertIn('nozzle obscured',r['reason'])
        self.assertTrue(r['native_vaoc_exit_verified'])
        self.assertFalse(r['manual_vaoc_recovery_may_be_required'])
        self.assertFalse(r['printer_print_authorized'])
        self.assertFalse(r['commissioning_modified'])
        self.assertEqual(self.g.writes,[])
        self.state_restored()
        self.assertTrue(Path(r['report_dir']).joinpath('report.json').is_file())

    def test_broken_camera_and_cancelled_cleanup_remains_unsafe(self):
        def guard():
            self.callbacks+=1
            if self.callbacks>=4:
                raise RuntimeError('Cancel entry invalidated postprint origin')
        self.guard=guard
        self.g.raise_on_measure='postprint_xy_01'
        r=self.execute()
        self.assertEqual(r['status'],'NOT_RUN')
        self.assertFalse(r['native_vaoc_exit_verified'])
        self.assertTrue(r['manual_vaoc_recovery_may_be_required'])
        self.assertTrue(self.g.native_vaoc)
        self.assertIn('VAOC_EXIT_UNVERIFIED',r['reason'])
        self.assertEqual(self.g.writes,[])

    def test_motor_off_during_camera_measurement_never_reenabled_in_gate_state(self):
        original=self.g.measure
        def disable_motor(matrix,label):
            result=original(matrix,label)
            self.g._vision_session_invalid=True
            self.g.motor_invalid=True
            return result
        self.g.measure=disable_motor
        r=self.execute()
        self.assertEqual(r['status'],'NOT_RUN')
        self.assertTrue(self.g._vision_session_invalid)
        self.assertTrue(r['manual_vaoc_recovery_may_be_required'])
        self.assertIn('VAOC_EXIT_UNVERIFIED',r['reason'])
        self.assertEqual(self.g.writes,[])

    def test_motor_signature_changed_before_camera_preflight_is_refused(self):
        self.g.motor_invalid=True
        with self.assertRaisesRegex(a.PostPrintCameraRefused,
                                    'motor enable signature'):
            self.execute()
        self.assertEqual(self.g.gcodes,[])

    def test_cancel_before_seventh_camera_capture_stops_further_frames(self):
        expected=self.g.ensure_ok
        def guard():
            self.callbacks+=1
            # Guard executes before every existing camera and movement check.
            if len(self.g.images)>=6:
                raise RuntimeError('CANCEL_PRINT entered while first six images captured')
        self.guard=guard
        r=self.execute()
        self.assertEqual(r['status'],'NOT_RUN')
        self.assertEqual(len(self.g.images),6)
        self.assertIn('CANCEL_PRINT entered',r['reason'])
        self.assertTrue(r['manual_vaoc_recovery_may_be_required'])
        self.assertEqual(self.g.ensure_ok,expected)
        self.assertEqual(self.g.writes,[])

    def test_mid_measurement_offset_change_is_detected(self):
        original=self.g.measure
        def measure(matrix,label):
            value=original(matrix,label)
            if label.endswith('01'):
                self.g.runtime_offsets[0]+=.01
            return value
        self.g.measure=measure
        r=self.execute()
        self.assertEqual(r['status'],'NOT_RUN')
        self.assertIn('Saved offsets changed',r['reason'])
        self.assertEqual(self.g.writes,[])
        self.assertFalse(r['printer_print_authorized'])

    def test_stale_camera_photo_sha_refuses(self):
        original=self.g.measure
        def corrupt(matrix,label):
            result=original(matrix,label)
            if label.endswith('02'):
                target=self.g.report['captures'][-1]['image']
                Path(target).write_bytes(b'camera image was altered after capture')
            return result
        self.g.measure=corrupt
        r=self.execute()
        self.assertEqual(r['status'],'NOT_RUN')
        self.assertIn('JPEG changed',r['reason'])
        self.assertEqual(self.g.gcodes.count('_VAOC_END'),1)

    def test_camera_watchdog_refuses_before_vaoc(self):
        def badguard():
            raise RuntimeError('Cancellation invalidated expected print')
        self.guard=badguard
        with self.assertRaisesRegex(RuntimeError,'Cancellation invalidated'):
            self.execute()
        self.assertEqual(self.g.gcodes,[])

    def test_guard_invalidated_during_measurement_aborts(self):
        def guard():
            self.callbacks+=1
            if self.callbacks==4:raise RuntimeError('Operator cancelled print')
        self.guard=guard
        r=self.execute()
        self.assertEqual(r['status'],'NOT_RUN')
        self.assertIn('Operator cancelled',r['reason'])
        self.assertEqual(self.g.gcodes.count('_VAOC_START'),1)
        self.state_restored()

    def test_nonfinite_camera_matrix_or_bed_calibration_is_rejected(self):
        self.g.report['camera_transform']=[[1.,0.],[1.,0.]]
        with self.assertRaisesRegex(a.PostPrintCameraRefused,'Unsafe or degenerate'):
            self.execute()
        self.assertEqual(self.g.gcodes,[])

    def test_no_movement_if_bad_camera_commissioning(self):
        self.g._commission_data=None
        with self.assertRaisesRegex(a.PostPrintCameraRefused,'commissioned'):
            self.execute()
        self.assertEqual(self.g.gcodes,[])


if __name__=='__main__':
    unittest.main()
