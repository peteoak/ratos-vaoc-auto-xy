"""RC16 release runtime gate: offline fake Moonraker acceptance.

No service or printer contact; every object is an explicitly grounded
status shape from installed original RC16 and source-only candidate addon.
"""
import ast
import copy
import importlib.util
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]
FILE=ROOT/'src/auto_xy_postprint_release_gate_rc16.py'
spec=importlib.util.spec_from_file_location('rc16_postprint_runtime_gate',FILE)
mod=importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def healthy(*,postprint=False):
    cfg={
        'auto_xy_gate':{},
        'auto_xy_ratos_handoff_rc16':{},
        'gcode_macro END_PRINT':{},
    }
    runtime={
        'configfile':{'config':cfg},
        'print_stats':{'state':'complete'},
        'virtual_sdcard':{'is_active':False},
        'gcode_macro _VAOC':{'is_started':False},
        'auto_xy_ratos_handoff_rc16':{
            'enabled':True,'armed':True,
            'sd_api_guarded':True,'resume_api_guarded':True,
            'busy':False,
        },
        'save_variables':{'variables':{
            'auto_xy_v2_fault':0,'auto_xy_v2_in_progress':0,
        }},
    }
    if postprint:
        cfg['auto_xy_postprint_rc16']={}
        for name in ('AUTO_XY_POSTPRINT_NEXT_ON',
                     'AUTO_XY_POSTPRINT_NEXT_OFF',
                     'AUTO_XY_POSTPRINT_STATUS'):
            cfg['gcode_macro '+name]={}
        runtime['auto_xy_postprint_rc16']={
            'enabled':True,'hook_installed':True,
            'ready_phase':'HANDLERS_ARMED',
            'cancel_entry_guard_healthy':True,
            'next_print_armed':False,
            'active_postprint_session':False,
            'owner_mechanical_clearance_ack':False,
        }
    return runtime,{'state':'ready'}


class Acceptance(unittest.TestCase):
    def test_python_39_grammar(self):
        self.assertTrue(ast.parse(FILE.read_text(),feature_version=(3,9)).body)

    def test_original_runtime_eligible_to_attempt_source_upgrade_not_print(self):
        r,p=healthy()
        q=mod.preinstall(r,p)
        self.assertEqual(q['gate'],'ORIGINAL_RC16_IDLE_READY')
        self.assertTrue(q['safe_to_attempt_source_upgrade'])
        self.assertFalse(q['printer_print_authorized'])
        self.assertFalse(q['postprint_motion_authorized'])

    def test_new_runtime_actually_ready_with_default_off(self):
        r,p=healthy(postprint=True)
        q=mod.after_install(r,p)
        self.assertEqual(q['gate'],'POSTPRINT_RUNTIME_GUARDS_VERIFIED')
        self.assertFalse(q['next_print_armed'])
        self.assertFalse(q['printer_print_authorized'])
        self.assertTrue(q['owner_trial_required'])

    def test_restored_source_runtime_requires_original_no_addon(self):
        r,p=healthy()
        q=mod.original_restored(r,p)
        self.assertEqual(q['gate'],'ORIGINAL_RUNTIME_READY_AFTER_RESTORE')
        self.assertFalse(q['source_restoration_verified_here'])
        r['auto_xy_postprint_rc16']={}
        with self.assertRaisesRegex(mod.ReleaseGateRefused,
                                    'POSTPRINT_ALREADY_LOADED'):
            mod.original_restored(r,p)

    def test_ready_does_not_mean_postprint_installed(self):
        r,p=healthy()
        with self.assertRaisesRegex(mod.ReleaseGateRefused,
                                    'POSTPRINT_CONFIG_EXTENSION_NOT_LOADED'):
            mod.after_install(r,p)

    def test_addon_waiting_for_handoff_is_not_accepted(self):
        r,p=healthy(postprint=True)
        post=r['auto_xy_postprint_rc16']
        post['ready_phase']='WAITING_FOR_PROTECTED_HANDOFF_READY'
        post['hook_installed']=False
        with self.assertRaisesRegex(mod.ReleaseGateRefused,
                                    'POSTPRINT_HOOK_NOT_INSTALLED'):
            mod.after_install(r,p)

    def test_wrong_ready_phase_even_with_hooks_true_is_not_accepted(self):
        r,p=healthy(postprint=True)
        r['auto_xy_postprint_rc16']['ready_phase']='INSTALLING_HANDLERS'
        with self.assertRaisesRegex(mod.ReleaseGateRefused,
                                    'POSTPRINT_KLIPPER_READY_ORDER_NOT_CONFIRMED'):
            mod.after_install(r,p)

    def test_missing_native_cancel_guard_is_not_accepted(self):
        r,p=healthy(postprint=True)
        r['auto_xy_postprint_rc16']['cancel_entry_guard_healthy']=False
        with self.assertRaisesRegex(mod.ReleaseGateRefused,
                                    'NATIVE_CANCEL_ENTRY_GUARD_NOT_HEALTHY'):
            mod.after_install(r,p)

    def test_unexpected_next_armed_and_active_session_refused(self):
        for key in ('next_print_armed','active_postprint_session',
                    'owner_mechanical_clearance_ack'):
            with self.subTest(key=key):
                r,p=healthy(postprint=True)
                r['auto_xy_postprint_rc16'][key]=True
                with self.assertRaises(mod.ReleaseGateRefused):
                    mod.after_install(r,p)

    def test_unknown_required_status_is_never_assumed_true_or_false(self):
        for key,path in (
            ('vaoc','gcode_macro _VAOC'),
            ('sd','virtual_sdcard'),
            ('original_handoff','auto_xy_ratos_handoff_rc16'),
            ('saved','save_variables'),
            ('config','configfile'),
        ):
            with self.subTest(key=key):
                r,p=healthy()
                r.pop(path)
                with self.assertRaises(mod.ReleaseGateRefused):
                    mod.preinstall(r,p)

    def test_print_running_paused_or_klipper_shutdown_refused(self):
        for state in ('printing','paused','warming',''):
            r,p=healthy()
            r['print_stats']['state']=state
            with self.subTest(state=state),\
                    self.assertRaises(mod.ReleaseGateRefused):
                mod.preinstall(r,p)
        r,p=healthy()
        p['state']='shutdown'
        with self.assertRaisesRegex(mod.ReleaseGateRefused,'KLIPPER_NOT_READY'):
            mod.preinstall(r,p)

    def test_sd_vaoc_busy_and_saved_fault_block_upgrade_and_postinstall(self):
        mods=[
            ('virtual_sdcard','is_active',True),
            ('gcode_macro _VAOC','is_started',True),
            ('auto_xy_ratos_handoff_rc16','busy',True),
            ('save_variables','variables',{
                'auto_xy_v2_fault':1,'auto_xy_v2_in_progress':0}),
            ('save_variables','variables',{
                'auto_xy_v2_fault':0,'auto_xy_v2_in_progress':1}),
        ]
        for name,key,value in mods:
            with self.subTest(name=name,key=key):
                r,p=healthy(postprint=True)
                r[name][key]=value
                with self.assertRaises(mod.ReleaseGateRefused):
                    mod.after_install(r,p)
                r,p=healthy()
                r[name][key]=value
                with self.assertRaises(mod.ReleaseGateRefused):
                    mod.preinstall(r,p)

    def test_disabled_or_unarmed_original_sd_resume_guards_rejected(self):
        for key in ('enabled','armed','sd_api_guarded','resume_api_guarded'):
            for value in (None,False):
                with self.subTest(key=key,value=value):
                    r,p=healthy()
                    r['auto_xy_ratos_handoff_rc16'][key]=value
                    with self.assertRaisesRegex(mod.ReleaseGateRefused,
                                                'RC16_PROTECTED_HANDOFF_NOT_FULLY_ARMED'):
                        mod.preinstall(r,p)

    def test_missing_native_end_print_section_refused(self):
        r,p=healthy()
        r['configfile']['config'].pop('gcode_macro END_PRINT')
        with self.assertRaisesRegex(mod.ReleaseGateRefused,
                                    'ORIGINAL_GATE_OR_NATIVE_END_PRINT'):
            mod.preinstall(r,p)

    def test_existing_partial_postprint_cfg_refused_before_upgrade(self):
        r,p=healthy()
        r['configfile']['config']['auto_xy_postprint_rc16']={}
        with self.assertRaisesRegex(mod.ReleaseGateRefused,
                                    'POSTPRINT_ALREADY_LOADED_OR_PARTIALLY_PRESENT'):
            mod.preinstall(r,p)

    def test_postprint_cfg_without_macros_rejected(self):
        r,p=healthy(postprint=True)
        r['configfile']['config'].pop('gcode_macro AUTO_XY_POSTPRINT_STATUS')
        with self.assertRaisesRegex(mod.ReleaseGateRefused,
                                    'POSTPRINT_OPERATOR_MACROS_NOT_LOADED'):
            mod.after_install(r,p)

    def test_missing_postprint_state_object_refused(self):
        r,p=healthy(postprint=True)
        r.pop('auto_xy_postprint_rc16')
        with self.assertRaisesRegex(mod.ReleaseGateRefused,
                                    'POSTPRINT_STATUS_OBJECT_MISSING'):
            mod.after_install(r,p)

    def test_readonly_pure_functions_do_not_mutate_moonraker_snapshot(self):
        r,p=healthy(postprint=True)
        original=copy.deepcopy((r,p))
        mod.after_install(r,p)
        self.assertEqual((r,p),original)
        r,p=healthy()
        original=copy.deepcopy((r,p))
        mod.preinstall(r,p)
        self.assertEqual((r,p),original)


if __name__=='__main__':
    unittest.main()
