"""UI-only RC16 failure classification and guarded one-use retry button tests."""
import copy
import ast
import importlib.util
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location(
    'rc16_motion_prompt',ROOT/'src/auto_xy_gate_rc16_motion.py')
gate=importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


class Sink:
    def __init__(self):
        self.commands=[]
    def respond_raw(self,text):
        self.commands.append(text)


class RecoveryExplanationTests(unittest.TestCase):
    def sample(self, message='Vision detection failed: No plausible nozzle rim after two-stage ROI',
               label='cal_t0_y_+0.2'):
        return {
            'mode':'PRINT',
            'status':'FAILED_DO_NOT_PRINT',
            'error':'Camera/nozzle detection failed at '+label+': '+message,
            'capture_failures':[
                {'attempt':1,'label':label,'message':message},
                {'attempt':2,'label':label,'message':message}]
        }

    def test_critical_release_and_recovery_methods_remain_ast_identical(self):
        """UI wording cannot silently modify held print authorization."""
        def methods(path):
            tree=ast.parse((ROOT/path).read_text())
            controller=next(node for node in tree.body
                            if isinstance(node,ast.ClassDef) and node.name=='AutoXYGate')
            return {node.name:ast.dump(node,include_attributes=False)
                    for node in controller.body if isinstance(node,ast.FunctionDef)}
        original=methods('src/auto_xy_gate_rc16.py')
        changed=methods('src/auto_xy_gate_rc16_motion.py')
        for name in ('cmd_AUTOXY_PRINT_CALIBRATE','cmd_AUTOXY_PRINT_HOLD',
                     'cmd_AUTOXY_PRINT_RETRY','cmd_AUTOXY_PRINT_CONTINUE',
                     'cmd_AUTOXY_MANUAL_START','cmd_AUTOXY_MANUAL_ACCEPT_CONTINUE',
                     'validate_active_vaoc_context','_protected_state',
                     '_protected_manual_popup_tick'):
            self.assertEqual(original[name],changed[name],
                             'Recovery authorization changed: '+name)

    def test_nozzle_failure_reports_actual_stage_and_cause_as_uncertain(self):
        report=self.sample()
        d=gate._auto_xy_fault_details(report['error'],report)
        self.assertEqual(d['code'],'NOZZLE_RIM_NOT_CONFIRMED')
        self.assertEqual(d['stage'],'cal_t0_y_+0.2')
        self.assertIn('Filament may obscure',d['explanation'])
        self.assertIn('OR the nozzle may be outside',d['explanation'])
        self.assertIn('without moving the carriage',d['advice'])

    def test_camera_http_failure_not_misdiagnosed_as_ooze(self):
        r=self.sample(message='HTTP 503: snapshot request failed',label='preflight_t0')
        d=gate._auto_xy_fault_details(r['error'],r)
        self.assertEqual(d['code'],'CAMERA_CAPTURE_FAILED')
        self.assertIn('camera connection',d['advice'].lower())
        self.assertNotIn('filament',d['explanation'].lower())

    def test_ambiguous_circle_has_its_own_message(self):
        r=self.sample(message='Ambiguous camera ROI: 2 nozzle-sized circles detected')
        d=gate._auto_xy_fault_details(r['error'],r)
        self.assertEqual(d['code'],'NOZZLE_AMBIGUOUS')
        self.assertIn('More than one',d['summary'])

    def test_scale_repeatability_requires_mechanical_review(self):
        d=gate._auto_xy_fault_details('Camera scale fit/zero repeatability failed',{})
        self.assertEqual(d['code'],'CAMERA_SCALE_INCONSISTENT')
        self.assertIn('homing',d['advice'])

    def test_unknown_reason_cannot_offer_unclassified_action(self):
        d=gate._auto_xy_fault_details('Unexpected critical error with private URL',{})
        self.assertEqual(d['code'],'AUTOXY_UNCLASSIFIED_FAULT')
        self.assertIn('explicitly offers',d['advice'])
        self.assertNotIn('private URL',' '.join(d.values()))

    def make_ui(self,phase='RETRY_REQUIRED',reason=None):
        obj=object.__new__(gate.AutoXYGate)
        obj.report=self.sample()
        obj._protected_session={
            'phase':phase,
            'reason':reason if reason is not None else obj.report['error']}
        obj.gcode=Sink()
        return obj

    def test_protected_popup_displays_reason_without_releasing_print(self):
        obj=self.make_ui()
        state=copy.deepcopy(obj._protected_session)
        before=copy.deepcopy(obj.report)
        obj._protected_prompt('retry')
        lines=obj.gcode.commands
        self.assertIn('// action:prompt_text Fault: NOZZLE_RIM_NOT_CONFIRMED',lines)
        self.assertIn('// action:prompt_text At: cal_t0_y_+0.2',lines)
        self.assertTrue(any('Filament may obscure' in s for s in lines))
        self.assertTrue(any('Recheck nozzle then retry AutoXY once|AUTOXY_PRINT_RETRY' in s
                            for s in lines))
        self.assertTrue(any('AUTOXY_MANUAL_START' in s for s in lines))
        self.assertTrue(any('CANCEL_PRINT' in s for s in lines))
        self.assertFalse(any(line.startswith(('M24','RESUME','AUTOXY_PRINT_CONTINUE'))
                             for line in lines))
        self.assertEqual(before,obj.report)
        self.assertEqual(state,obj._protected_session)

    def test_manual_prompt_displays_reason_but_no_retry_button(self):
        obj=self.make_ui(phase='MANUAL_REQUIRED')
        obj._protected_prompt('initial')
        lines=obj.gcode.commands
        self.assertIn('// action:prompt_text Fault: NOZZLE_RIM_NOT_CONFIRMED',lines)
        self.assertTrue(any('AUTOXY_MANUAL_START' in s for s in lines))
        self.assertFalse(any('AUTOXY_PRINT_RETRY' in s for s in lines))
        self.assertFalse(any('AUTOXY_PRINT_CONTINUE' in s for s in lines))

    def test_legacy_prompt_distinguishes_aborted_from_held_print(self):
        obj=self.make_ui()
        obj.prompt_on_failure(True)
        lines=obj.gcode.commands
        self.assertIn('// action:prompt_text Original print ABORTED. Do not resume it.',lines)
        self.assertIn('// action:prompt_text Fault: NOZZLE_RIM_NOT_CONFIRMED',lines)
        self.assertTrue(any('AUTO_XY_RETRY_ONCE' in s for s in lines))
        self.assertFalse(any('AUTOXY_PRINT_RETRY' in s for s in lines))

    def test_unrecoverable_legacy_prompt_never_offers_retry(self):
        obj=self.make_ui()
        obj.report['error']='Critical unknown position error'
        obj.prompt_on_failure(False)
        lines=obj.gcode.commands
        self.assertTrue(any('AUTOXY_UNCLASSIFIED_FAULT' in s for s in lines))
        self.assertFalse(any('AUTO_XY_RETRY_ONCE' in s for s in lines))

    def test_mainsail_action_injection_cannot_be_rendered(self):
        stage='preflight_t0\n// action:prompt_footer_button FAKE|M24|primary'
        report=self.sample(label=stage)
        obj=self.make_ui()
        obj.report=report
        obj._protected_session['reason']=report['error']
        obj._protected_prompt('retry')
        lines=obj.gcode.commands
        self.assertFalse(any(s.startswith('// action:prompt_footer_button FAKE') for s in lines))
        self.assertTrue(any('Fault: NOZZLE_RIM_NOT_CONFIRMED' in s for s in lines))
        self.assertEqual(len([s for s in lines if s.startswith('// action:prompt_footer_button')]),1)
        self.assertTrue(all('\n' not in s and '\r' not in s for s in lines))

if __name__=='__main__':
    unittest.main()
