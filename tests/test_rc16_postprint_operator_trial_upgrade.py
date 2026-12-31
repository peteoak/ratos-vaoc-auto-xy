"""Source-pinned final-only RatOS native owner end-hook transactional upgrade.

All paths are temporary. Klipper, Moonraker, source download, restart and
interactive sudo are mocked. No physical printer, file or offset is touched.
"""
import ast
import importlib.util
import json
from pathlib import Path
import tempfile
from unittest.mock import patch
import unittest

ROOT=Path(__file__).resolve().parents[1]
SCRIPT=ROOT/'scripts/rc16_postprint_operator_trial_upgrade.py'
spec=importlib.util.spec_from_file_location('final_end_hook_upgrade',SCRIPT)
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
class Installer(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root=Path(temp.name)
        self.base=root/'auto_xy'
        (self.base/'klipper').mkdir(parents=True)
        (self.base/'workers').mkdir(parents=True)
        self.backups=root/'private'
        self.backups.mkdir()
        self.saved=(m.BASE,m.BACKUPS)
        m.BASE,m.BACKUPS=self.base,self.backups
        self.addCleanup(setattr,m,'BASE',self.saved[0])
        self.addCleanup(setattr,m,'BACKUPS',self.saved[1])
        m.LAST_RECEIPT=None
        handoff=(ROOT/'src/auto_xy_ratos_handoff_rc16_postprint_sdreset_rc16.py').read_bytes()
        worker=(ROOT/'src/tools/rc16_postprint_inline_lifecycle_rc16.py').read_bytes()
        self.assertIn(m.blob(handoff),m.HANDOFF_BLOBS)
        self.assertEqual(m.blob(worker),m.WORKER_BLOB)
        (self.base/'klipper/auto_xy_ratos_handoff_rc16.py').write_bytes(handoff)
        (self.base/'workers/rc16_postprint_terminal_lab.py').write_bytes(worker)
        self.original=(ROOT/'src/auto_xy_postprint_inline_motion_rc16.py').read_bytes()
        self.assertEqual(m.blob(self.original),m.SOURCES[0][2])
        (self.base/'klipper/auto_xy_postprint_rc16.py').write_bytes(self.original)
        self.new={}
        for name,dest,old,new in m.SOURCES:
            # This installer is an immutable *older* PR66/PR67 release.
            # Keep its original camera version fixture even after the
            # current branch fixes the later PR67 shipped camera helper.
            fixture=('tests/fixtures/rc16_pr67_final_only_camera_original.py'
                     if name=='src/auto_xy_postprint_final_only_camera_rc16.py'
                     else 'tests/fixtures/rc16_pr67_operator_trial_original.py'
                     if name=='src/auto_xy_postprint_operator_trial_rc16.py'
                     else 'tests/fixtures/rc16_pr69_report_source.py'
                     if name=='src/auto_xy_postprint_final_only_report_rc16.py'
                     else name)
            buf=(ROOT/fixture).read_bytes()
            self.assertEqual(m.blob(buf),new)
            self.new[dest]=buf
            if old is None:self.assertFalse((self.base/'klipper'/dest).exists())
        self.owner=root/'saved_offsets.txt'
        self.owner.write_bytes(b'idex_xoffset=-.127329409629779')
        self.config=root/'printer.cfg'
        self.config.write_bytes(b'BEACON ORIGINAL CONFIG\n#*# SAVE_CONFIG\n')
        self.patches=[
            patch.object(m,'live',side_effect=lambda expect_new=False:{
                'status':'FINAL_ONLY_NATIVE_HOOK_IDLE_GUARDED'
                    if expect_new else 'ORIGINAL_PR62_IDLE_GUARDED'}),
            patch.object(m,'running',return_value={
                'MainPID':'222','InvocationID':'a'*32,
                'ActiveState':'active','SubState':'running'}),
            patch.object(m,'sudo_auth',return_value=None),
            patch.object(m,'downloads',return_value=self.new),
            patch.object(m,'restart',side_effect=lambda old,expect_new:
                {'status':'FINAL_ONLY_NATIVE_HOOK_IDLE_GUARDED'
                    if expect_new else 'ORIGINAL_PR62_IDLE_GUARDED'})
        ]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)
    def test_readonly_check_no_writes(self):
        self.assertEqual(m.inspect()['status'],
                         'READY_FOR_SUPERVISED_FINAL_ONLY_SOURCE_INSTALL')
        self.assertEqual(list(self.backups.iterdir()),[])
        self.assertEqual((self.base/'klipper/auto_xy_postprint_rc16.py').read_bytes(),
                         self.original)
        self.assertFalse((self.base/'klipper/auto_xy_postprint_user_end_hook_rc16.py').exists())
    def test_upgrade_one_source_five_new_modules_and_rollback_exact(self):
        res=m.install()
        self.assertEqual(res['status'],'NEW_RUNTIME_VERIFIED')
        self.assertFalse(res['camera_motion_authorized'])
        self.assertFalse(res['native_vaoc_active_print_qualified'])
        self.assertFalse(res['physical_printer_tested'])
        self.assertEqual(m.inspect()['status'],
                         'FINAL_ONLY_CODE_INSTALLED_DEFAULT_OFF')
        for dest,buf in self.new.items():
            self.assertEqual((self.base/'klipper'/dest).read_bytes(),buf)
        rc=Path(res['receipt'])
        self.assertEqual(rc.stat().st_mode&0o777,0o600)
        self.assertEqual(rc.parent.stat().st_mode&0o777,0o700)
        doc=json.loads(rc.read_text())
        self.assertEqual(doc['schema'],m.SCHEMA)
        self.assertEqual(len(doc['files']),len(m.SOURCES))
        for _,dest,old,new in m.SOURCES:
            if old is None:self.assertIsNone(doc['files'][dest]['old_blob'])
        out=m.rollback(str(rc))
        self.assertEqual(out['status'],'ORIGINAL_RUNTIME_VERIFIED')
        self.assertEqual((self.base/'klipper/auto_xy_postprint_rc16.py').read_bytes(),
                         self.original)
        for _,dest,old,new in m.SOURCES[1:]:
            self.assertFalse((self.base/'klipper'/dest).exists())
        self.assertEqual(self.owner.read_bytes(),b'idex_xoffset=-.127329409629779')
        self.assertEqual(self.config.read_bytes(),b'BEACON ORIGINAL CONFIG\n#*# SAVE_CONFIG\n')
    def test_failed_runtime_restart_restores_original_and_unlinks_new(self):
        calls=[]
        def fail_once(before,expect_new):
            calls.append(expect_new)
            if len(calls)==1:raise m.Refuse('SIMULATED_NEW_RUNTIME_REFUSED')
            return {'status':'ORIGINAL_PR62_IDLE_GUARDED'}
        with patch.object(m,'restart',side_effect=fail_once):
            with self.assertRaisesRegex(m.Refuse,
                                        'INSTALL_REFUSED_ORIGINAL_RUNTIME_RESTORED'):
                m.install()
        self.assertEqual(calls,[True,False])
        self.assertEqual((self.base/'klipper/auto_xy_postprint_rc16.py').read_bytes(),
                         self.original)
        for _,dest,old,new in m.SOURCES[1:]:
            self.assertFalse((self.base/'klipper'/dest).exists())
    def test_unknown_owner_modification_blocks_without_backup(self):
        (self.base/'klipper/auto_xy_postprint_rc16.py').write_bytes(b'#custom')
        with self.assertRaisesRegex(m.Refuse,'UNKNOWN_OWNER_MODIFIED'):
            m.inspect()
        self.assertEqual(list(self.backups.iterdir()),[])
    def test_partial_helper_changes_and_owner_edited_rollback_refuse(self):
        newkey=m.SOURCES[1][1]
        (self.base/'klipper'/newkey).write_bytes(b'#owner')
        with self.assertRaisesRegex(m.Refuse,'UNKNOWN_OWNER_MODIFIED'):
            m.inspect()
        (self.base/'klipper'/newkey).unlink()
        res=m.install()
        (self.base/'klipper'/newkey).write_bytes(b'#owner edit')
        with self.assertRaisesRegex(m.Refuse,'OWNER_EDIT_OR_SOURCE_MODE_REFUSED'):
            m.rollback(res['receipt'])
    def test_private_backup_corruption_refuses(self):
        res=m.install()
        receipt=Path(res['receipt'])
        (receipt.parent/'original_0.py').write_bytes(b'#not original')
        with self.assertRaisesRegex(m.Refuse,'PRIVATE_BACKUP_CORRUPTED'):
            m.rollback(str(receipt))
        self.assertEqual((self.base/'klipper/auto_xy_postprint_rc16.py').read_bytes(),
                         self.new['auto_xy_postprint_rc16.py'])
    def test_pin_and_python39_and_no_owner_print_settings_writes(self):
        raw=SCRIPT.read_text()
        self.assertTrue(ast.parse(raw,feature_version=(3,9)).body)
        self.assertEqual(len(m.SOURCES),6)
        self.assertNotIn('printer.cfg',repr(m.SOURCES))
        self.assertNotIn('auto_xy_gate.py',repr(m.SOURCES))
        self.assertNotIn('auto_xy_ratos_handoff_rc16.py',repr(m.SOURCES))
        self.assertNotIn('rc16_postprint_terminal_lab.py',repr(m.SOURCES))
class LoadedRatOSMacroReview(unittest.TestCase):
    def setUp(self):
        end="""SET_GCODE_VARIABLE MACRO=START_PRINT VARIABLE=is_printing_gcode VALUE=False
_USER_END_PRINT_BEFORE_HEATERS_OFF
TURN_OFF_HEATERS
_END_PRINT_AFTER_HEATERS_OFF
_USER_END_PRINT_PARK
_END_PRINT_PARK
{% if printer['dual_carriage'] is not defined %}
    M84
{% endif %}
RESTORE_GCODE_STATE NAME=end_print_state
{% if printer['dual_carriage'] is defined %}
    M84
{% endif %}
"""
        # The real RatOS source contains both non-IDEX and IDEX M84;
        # only IDEX motor disable AFTER native END_PRINT park is relevant.
        self.cfg={name:{} for name in (
            'auto_xy_gate','auto_xy_ratos_handoff_rc16',
            'auto_xy_postprint_rc16','gcode_macro START_PRINT',
            'gcode_macro _VAOC_START','gcode_macro _START_VAOC',
            'gcode_macro _VAOC_END','gcode_macro _VAOC_LOAD_TOOL',
            'gcode_macro _VAOC_MOVE')}
        self.cfg['gcode_macro END_PRINT']={'gcode':end}
        self.cfg['gcode_macro _USER_END_PRINT_PARK']={'gcode':''}
        self.cfg['heater_bed']={'control':'pid'}
        self.status={
            'configfile':{'config':self.cfg},
            'print_stats':{'state':'complete'},
            'virtual_sdcard':{'is_active':False,'file_path':'previous.gcode'},
            'gcode_macro _VAOC':{'is_started':False},
            'auto_xy_ratos_handoff_rc16':{
                'enabled':True,'armed':True,'busy':False,
                'sd_api_guarded':True,'resume_api_guarded':True},
            'save_variables':{'variables':{
                'auto_xy_v2_fault':0,'auto_xy_v2_in_progress':0}}}
        self.post={
            'enabled':True,'hook_installed':True,
            'cancel_entry_guard_healthy':True,
            'next_print_armed':False,
            'active_postprint_session':False,
            'owner_mechanical_clearance_ack':False,
            'replaces_end_print':False,'replaces_finish_gate':False,
            'terminal_position_proof':'SIGNED_INLINE_ANCHOR_V2',
            'printing_start_marker':'AUTHENTICATED_PRINTING_BEGAN_V1',
            'postprint_measurement_type':'ABSOLUTE_FINAL_XY_V1',
            'original_end_hook_registered':True,
            'native_vaoc_active_print_qualified':False,
            'operator_supervised_postprint_trial_available':True,
            'native_macro_source_fingerprints_match':True,
        }
        def get(path):
            if path=='/printer/info':return {'state':'ready'}
            if path.endswith('?auto_xy_postprint_rc16'):
                return {'status':{'auto_xy_postprint_rc16':self.post}}
            return {'status':self.status}
        self.patch=patch.object(m,'moon',side_effect=get)
        self.patch.start()
        self.addCleanup(self.patch.stop)
    def test_original_and_new_runtime_are_idle_and_native_end_unchanged(self):
        self.assertEqual(m.live(expect_new=False)['status'],
                         'ORIGINAL_PR62_IDLE_GUARDED')
        self.assertEqual(m.live(expect_new=True)['status'],
                         'FINAL_ONLY_NATIVE_HOOK_IDLE_GUARDED')
    def test_original_nonidex_M84_before_idex_does_not_confuse_order(self):
        s=self.cfg['gcode_macro END_PRINT']['gcode']
        s=s.replace('_USER_END_PRINT_PARK',
                    'M84\n_USER_END_PRINT_PARK')
        self.cfg['gcode_macro END_PRINT']['gcode']=s
        self.assertEqual(m.live(expect_new=False)['status'],
                         'ORIGINAL_PR62_IDLE_GUARDED')
    def test_owner_custom_endprint_disable_motors_after_native_hook_allowed(self):
        code=self.cfg['gcode_macro END_PRINT']['gcode']
        self.cfg['gcode_macro END_PRINT']['gcode']=code.replace(
            '    M84', '    DISABLE_MOTORS')
        self.assertEqual(m.live(expect_new=False)['status'],
                         'ORIGINAL_PR62_IDLE_GUARDED')

    def test_owner_nonempty_hook_and_changed_native_order_refuse(self):
        self.cfg['gcode_macro _USER_END_PRINT_PARK']['gcode']='M118 user!'
        with self.assertRaisesRegex(m.Refuse,'NONEMPTY_OWNER_END_PRINT_HOOK'):
            m.live()
        self.cfg['gcode_macro _USER_END_PRINT_PARK']['gcode']=''
        self.cfg['gcode_macro END_PRINT']['gcode'] = (
            'SET_GCODE_VARIABLE MACRO=START_PRINT VARIABLE=is_printing_gcode VALUE=False\n'
            'M84\n_USER_END_PRINT_PARK\n_END_PRINT_PARK\n')
        with self.assertRaisesRegex(m.Refuse,'NATIVE_END_PRINT_PHASE_ORDER'):
            m.live()
    def test_active_paused_print_or_armed_next_refused(self):
        for status in ('printing','paused','error'):
            self.status['print_stats']['state']=status
            with self.subTest(status=status):
                with self.assertRaisesRegex(m.Refuse,'PRINT_NOT_SAFELY_IDLE'):
                    m.live()
        self.status['print_stats']['state']='complete'
        self.post['next_print_armed']=True
        with self.assertRaisesRegex(m.Refuse,'ORIGINAL_POSTPRINT_RUNTIME_NOT_IDLE'):
            m.live()
    def test_new_runtime_must_explicitly_remain_default_off(self):
        self.post['native_vaoc_active_print_qualified']=True
        with self.assertRaisesRegex(m.Refuse,
                                    'NEW_HOOK_RUNTIME_OR_DEFAULT_OFF_NOT_VERIFIED'):
            m.live(expect_new=True)

if __name__=='__main__':
    unittest.main()
