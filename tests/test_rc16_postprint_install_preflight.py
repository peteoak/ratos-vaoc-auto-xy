"""Unit tests for NO-GCODE, privacy-conscious post-print readiness collector."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

PATH=Path(__file__).resolve().parents[1]/'scripts/rc16_postprint_install_preflight.py'
spec=importlib.util.spec_from_file_location('postprint_readonly_audit',PATH)
tool=importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


class SafetyReadinessTests(unittest.TestCase):
    def test_active_macro_privacy_and_conflicts(self):
        password='very_private_camera_password'
        config={
            'gcode_macro _USER_END_PRINT_PARK':{
                'gcode':'_VAOC_START\nM84\nPASSWORD='+password},
            'gcode_macro END_PRINT':{'gcode':'_USER_END_PRINT_PARK\nM84\n'},
            'auto_xy_gate':{'camera_url':'http://example.invalid/?password='+password},
            'dual_carriage':{},
        }
        row=tool.summarize_active_config(config)
        self.assertTrue(row['macros']['_USER_END_PRINT_PARK']['present'])
        self.assertIn('DISABLE_MOTORS',row['macros']['_USER_END_PRINT_PARK']['motion_or_print_tokens'])
        self.assertIn('VAOC',row['macros']['_USER_END_PRINT_PARK']['motion_or_print_tokens'])
        self.assertFalse(row['macros']['_USER_END_PRINT_FINISHED']['present'])
        self.assertTrue(row['dual_carriage_section_present'])
        self.assertTrue(row['auto_xy_gate_section_present'])
        self.assertNotIn(password,json.dumps(row))
        self.assertNotIn('example.invalid',json.dumps(row))

    def test_snapshot_idle_only_with_native_vaoc_closed(self):
        obj={'print_stats':{'state':'complete'},
             'virtual_sdcard':{'is_active':False},
             'gcode_macro _VAOC':{'is_started':False},
             'auto_xy_ratos_handoff_rc16':{
                 'enabled':True,'armed':True,
                 'sd_api_guarded':True,'resume_api_guarded':True}}
        found=tool.summarize_status(obj,list(obj))
        self.assertTrue(found['printer_idle_now'])
        self.assertTrue(found['protected_handoff']['sd_api_guarded'])
        obj['gcode_macro _VAOC']['is_started']=True
        self.assertFalse(tool.summarize_status(obj,list(obj))['printer_idle_now'])
        obj['gcode_macro _VAOC'].pop('is_started')
        self.assertFalse(tool.summarize_status(obj,list(obj))['printer_idle_now'])

    def test_current_print_is_not_idle(self):
        obj={'print_stats':{'state':'printing'},
             'virtual_sdcard':{'is_active':True},
             'gcode_macro _VAOC':{'is_started':False}}
        self.assertFalse(tool.summarize_status(obj,list(obj))['printer_idle_now'])
        obj['print_stats']['state']='paused'
        self.assertFalse(tool.summarize_status(obj,list(obj))['printer_idle_now'])

    def test_no_moonraker_never_claims_active_hook(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(tool,'get_moonraker',side_effect=OSError('unreachable')):
                result=tool.audit(Path(tmp))
            self.assertNotIn('active_klipper_config',result)
            self.assertFalse(result['ready_to_install_live_postprint_camera_motion'])
            self.assertFalse(result['physical_finished_part_clearance_qualified'])
            self.assertFalse(result['changes_made_to_printer'])
            self.assertEqual(result['moonraker_query']['error_type'],'OSError')
            self.assertNotIn('unreachable',json.dumps(result))

    def test_existing_user_hook_is_not_modified(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            old='[gcode_macro _USER_END_PRINT_PARK]\ngcode:\n  G28\n  _VAOC_START\n'
            (root/'printer.cfg').write_text(old)
            (root/'ratos.cfg').write_text('[gcode_macro END_PRINT]\ngcode:\n M84\n')
            before={x.name:x.read_bytes() for x in root.iterdir()}
            found=tool.scan_local_cfg(root)
            self.assertTrue(found['source_only_not_active_config'])
            self.assertEqual(found['macros_found']['_USER_END_PRINT_PARK']['definitions'],1)
            self.assertEqual(before,{x.name:x.read_bytes() for x in root.iterdir()})

    def test_duplicate_source_hook_reported_not_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'first.cfg').write_text('[gcode_macro _USER_END_PRINT_PARK]\ngcode:\n M84\n')
            (root/'second.cfg').write_text('[gcode_macro _USER_END_PRINT_PARK]\ngcode:\n G28\n')
            result=tool.scan_local_cfg(root)
            self.assertEqual(result['macros_found']['_USER_END_PRINT_PARK']['definitions'],2)
            self.assertTrue(result['macros_found']['_USER_END_PRINT_PARK']['possible_conflict'])

    def test_symlinked_config_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            target=root/'outside.txt'
            target.write_text('[gcode_macro _USER_END_PRINT_PARK]\ngcode:\n G28\n')
            (root/'linked.cfg').symlink_to(target)
            result=tool.scan_local_cfg(root)
            self.assertEqual(result['macros_found']['_USER_END_PRINT_PARK']['definitions'],0)

    def test_invalid_config_section_doesnt_appear_as_present(self):
        config={'gcode_macro _USER_END_PRINT_PARK':None}
        self.assertEqual(tool.summarize_active_config(config)['macros']
                         ['_USER_END_PRINT_PARK']['present'],True)
        self.assertEqual(tool.summarize_active_config(config)['macros']
                         ['_USER_END_PRINT_PARK']['valid'],False)

    def test_no_gcode_is_baked_into_audit(self):
        with patch.object(tool,'get_moonraker',return_value=(
                tool.summarize_active_config({}),
                tool.summarize_status({'print_stats':{'state':'complete'},
                    'virtual_sdcard':{'is_active':False},
                    'gcode_macro _VAOC':{'is_started':False}},[]))):
            report=tool.audit(read_source=False)
            self.assertTrue(report['current_printer_status']['printer_idle_now'])
            self.assertFalse(report['ready_to_install_live_postprint_camera_motion'])
            self.assertFalse(report['gcode_or_movement_sent'])
            self.assertTrue(report['source_version_pinned_install_not_yet_available'])
            self.assertEqual(report['postprint_terminal_marker_in_generated_file'],
                             'NOT_ESTABLISHED')


if __name__=="__main__":
    unittest.main()
