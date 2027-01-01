"""RC16 print recovery: actual camera zero-repeatability fault explained.

Pure Python offline fake Klipper. No printer, offsets, G-code executed.
Protected recovery authorization methods must stay AST-identical.
"""
import ast
import importlib.util
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location(
    'rc16_installed_fault_popup',ROOT/'src/auto_xy_gate_rc16_recovery_detail.py')
gate=importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)

class Sink:
    def __init__(self):self.messages=[]
    def respond_raw(self,command):self.messages.append(command)

class RecoveryDetails(unittest.TestCase):
    def controller(self,reason='Camera scale fit/zero repeatability failed (0.0066/0.0369 mm)',
                   phase='MANUAL_REQUIRED',report=None):
        item=gate.AutoXYGate.__new__(gate.AutoXYGate)
        item.tol=.030
        item._protected_session={'reason':reason,'phase':phase,
                                 'retry_used':False,'initial_offsets':(0,0,0)}
        item.report=report if report is not None else {
            'error':reason,'status':'FAILED_DO_NOT_PRINT','mode':'PRINT',
            'calibrations':[{'tool':0,'fit_mm':.0066,
                             'zero_gap_mm':.0369}]}
        item.gcode=Sink()
        return item

    def test_real_owner_failure_shows_each_real_value_and_reason(self):
        x=self.controller()
        msg=x._protected_failure_description()
        self.assertIn('T0;',msg)
        self.assertIn('fit 0.0066 mm PASS',msg)
        self.assertIn('zero-position agreement 0.0369 mm FAIL',msg)
        self.assertIn('limit 0.0300 mm',msg)
        self.assertIn('NOT T0-to-T1 nozzle alignment',msg)
        self.assertNotIn('Camera scale or position repeatability failed;',msg)
        self.assertEqual(x.report['status'],'FAILED_DO_NOT_PRINT')
        self.assertEqual(x._protected_session['phase'],'MANUAL_REQUIRED')

    def test_manual_popup_shows_reason_and_exact_no_retry_explanation(self):
        x=self.controller()
        x._protected_prompt('initial')
        text='\n'.join(x.gcode.messages)
        self.assertIn('0.0369 mm FAIL',text)
        self.assertIn('0.0066 mm PASS',text)
        self.assertIn('No safely verified one-time automatic retry',text)
        self.assertIn('AUTOXY_MANUAL_START|primary',text)
        self.assertIn('CANCEL_PRINT|error',text)
        self.assertNotIn('M24|',text)

    def test_retry_page_preserves_guarded_button_only(self):
        x=self.controller(phase='RETRY_REQUIRED')
        x._protected_prompt('retry')
        text='\n'.join(x.gcode.messages)
        self.assertIn('0.0369 mm FAIL',text)
        self.assertIn('One guarded automatic retry is available.',text)
        self.assertIn('AUTOXY_PRINT_RETRY|primary',text)
        self.assertIn('AUTOXY_MANUAL_START|secondary',text)

    def test_after_consumed_retry_explains_manual(self):
        x=self.controller()
        x._protected_session['retry_used']=True
        self.assertIn('already attempted',x._protected_retry_explanation())

    def test_axis_fit_failure_is_independently_labeled(self):
        x=self.controller(reason='Camera scale fit/zero repeatability failed (0.0470/0.0020 mm)')
        s=x._protected_failure_description()
        self.assertIn('fit 0.0470 mm FAIL',s)
        self.assertIn('zero-position agreement 0.0020 mm PASS',s)

    def test_error_text_is_single_line_and_length_bounded(self):
        x=self.controller(reason='Camera/nozzle detection failed at preflight_t0: bad\r\n'
                          +'<#>'.join(['too long']*100))
        text=x._protected_failure_description()
        self.assertNotIn('\r',text)
        self.assertNotIn('\n',text)
        self.assertLess(len(text),370)

    def test_missing_report_and_malformed_numeric_no_exception(self):
        x=self.controller(
            reason='Camera scale fit/zero repeatability failed (nan/+inf mm)',
            report={})
        self.assertIn('AutoXY calibration stopped',x._protected_failure_description())
        x._protected_session={}
        self.assertIn('did not establish',x._protected_failure_description())

    def test_no_hard_failure_or_print_gate_behavior_changes(self):
        # Verify the authorized print path is only described, never called
        # from the new display helpers.
        source=(ROOT/'src/auto_xy_gate_rc16_recovery_detail.py').read_text()
        tree=ast.parse(source,feature_version=(3,9))
        controller=next(n for n in tree.body if
                        isinstance(n,ast.ClassDef) and n.name=='AutoXYGate')
        methods={n.name:n for n in controller.body if
                 isinstance(n,ast.FunctionDef)}
        for name in ('_protected_failure_description',
                     '_protected_retry_explanation'):
            method=methods[name]
            calls={n.func.attr for n in ast.walk(method)
                   if isinstance(n,ast.Call) and
                   isinstance(n.func,ast.Attribute)}
            self.assertTrue({'replace','split'}.intersection(calls)
                            if name.endswith('description') else True)
            for forbidden in ('run_gcode','run_script_from_command',
                              'cmd_AUTOXY_PRINT_CONTINUE','cmd_AUTOXY_MANUAL_START',
                              'cmd_AUTOXY_PRINT_RETRY','move','select',
                              'save_report','record','set_flag'):
                self.assertNotIn(forbidden,calls)

if __name__=='__main__':unittest.main()
