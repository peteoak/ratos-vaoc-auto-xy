"""Single-file protected inline terminal-position patch, offline recovery tests.

All writes occur in disposable temp roots. No Klipper restart, sudo, G-code,
heating, camera or hardware actions are performed by these tests.
"""
import ast
from pathlib import Path
import importlib.util
import json
import tempfile
import unittest
from unittest.mock import patch
from subprocess import CompletedProcess

ROOT=Path(__file__).resolve().parents[1]
FILE=ROOT/'scripts/rc16_postprint_inline_footer_fix.py'
spec=importlib.util.spec_from_file_location('inline_footer_patch',FILE)
tool=importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)
TARGET='klipper/auto_xy_postprint_rc16.py'
WORKER='workers/rc16_postprint_terminal_lab.py'

class SafeOneFileUpgrade(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base=Path(temp.name)/'auto_xy'
        for sub in ('klipper','workers'):
            (self.base/sub).mkdir(parents=True)
        self.backups=Path(temp.name)/'private_backups'
        self.backups.mkdir()
        self.old_paths=tool.BASE,tool.BACKUPS
        tool.BASE,tool.BACKUPS=self.base,self.backups
        self.addCleanup(setattr,tool,'BASE',self.old_paths[0])
        self.addCleanup(setattr,tool,'BACKUPS',self.old_paths[1])
        self.old=(ROOT/'src/auto_xy_postprint_inline_runtime_rc16.py').read_bytes()
        self.new=(ROOT/'src/auto_xy_postprint_inline_footer_rc16.py').read_bytes()
        self.worker=(ROOT/'src/tools/rc16_postprint_inline_rc16.py').read_bytes()
        self.handoff=(ROOT/'src/auto_xy_ratos_handoff_rc16_postprint_sdreset_rc16.py').read_bytes()
        self.assertEqual(tool.git_blob(self.old),tool.SOURCES[0][2])
        self.assertEqual(tool.git_blob(self.new),tool.SOURCES[0][3])
        self.assertEqual(tool.git_blob(self.worker),tool.INLINE_WORKER_BLOB)
        self.assertIn(tool.git_blob(self.handoff),tool.HANDOFF_BLOBS)
        (self.base/TARGET).write_bytes(self.old)
        (self.base/WORKER).write_bytes(self.worker)
        (self.base/'klipper/auto_xy_ratos_handoff_rc16.py').write_bytes(self.handoff)
        self.owner=Path(temp.name)/'private_xy_offsets'
        self.owner.write_bytes(b'OWNER OFFSETS UNCHANGED')
        self.config=Path(temp.name)/'printer.cfg'
        self.config.write_bytes(b'#*# [heater_bed]\n#*# control = pid\n')
        self.mocks=[
            patch.object(tool,'runtime',
                  side_effect=lambda expect_inline=True,expect_footer_fix=False:
                     {'status':'SIGNED_TERMINAL_RUNTIME_IDLE_PROTECTED'
                               if expect_footer_fix else
                               'INLINE_RUNTIME_IDLE_PROTECTED'}),
            patch.object(tool,'_systemd_props',return_value={
                'MainPID':'100','InvocationID':'a'*32,
                'ActiveState':'active','SubState':'running'}),
            patch.object(tool,'_restart',
                   side_effect=lambda old,expect_inline=True,expect_footer_fix=False:
                      {'status':'SIGNED_TERMINAL_RUNTIME_IDLE_PROTECTED'
                                if expect_footer_fix else
                                'INLINE_RUNTIME_IDLE_PROTECTED'}),
            patch.object(tool,'_tty_sudo',return_value=None),
            patch.object(tool,'_new_candidates',
                  return_value={TARGET:self.new}),
        ]
        for obj in self.mocks:
            obj.start()
            self.addCleanup(obj.stop)

    def test_read_only_check_no_side_effects(self):
        self.assertEqual(tool.check()['status'],
                         'READY_FOR_SUPERVISED_FOOTER_FIX')
        self.assertFalse(list(self.backups.iterdir()))
        self.assertEqual((self.base/TARGET).read_bytes(),self.old)

    def test_one_file_install_full_receipt_and_exact_rollback(self):
        got=tool.install()
        self.assertEqual(got['status'],'NEW_RUNTIME_VERIFIED')
        self.assertEqual(got['source_state'],
                         'SIGNED_TERMINAL_RUNTIME_MODULE_VERIFIED')
        self.assertFalse(got['physical_printer_tested'])
        self.assertEqual((self.base/TARGET).read_bytes(),self.new)
        self.assertEqual((self.base/WORKER).read_bytes(),self.worker)
        self.assertEqual(self.owner.read_bytes(),b'OWNER OFFSETS UNCHANGED')
        self.assertIn(b'control = pid',self.config.read_bytes())
        self.assertEqual(tool.check()['status'],'FOOTER_FIX_ALREADY_PRESENT')
        receipt=Path(got['receipt'])
        self.assertEqual(receipt.stat().st_mode & 0o777,0o600)
        self.assertEqual(receipt.parent.stat().st_mode & 0o777,0o700)
        state=json.loads(receipt.read_text())
        self.assertEqual(state['schema'],'rc16-postprint-inline-footer-v1')
        self.assertEqual(len(state['files']),1)
        self.assertEqual(state['files'][TARGET]['original_blob'],
                         tool.git_blob(self.old))
        rollback=tool.rollback(str(receipt))
        self.assertEqual(rollback['status'],'ORIGINAL_RUNTIME_VERIFIED')
        self.assertEqual((self.base/TARGET).read_bytes(),self.old)
        self.assertEqual((self.base/WORKER).read_bytes(),self.worker)

    def test_restart_failure_rolls_back_exact_bytes(self):
        attempts=[]
        def fail_once(old,expect_inline=True,expect_footer_fix=False):
            attempts.append(expect_footer_fix)
            if len(attempts)==1:raise tool.Refuse('KLIPPER_RESTART_FAILED')
            return {'status':'INLINE_RUNTIME_IDLE_PROTECTED'}
        with patch.object(tool,'_restart',side_effect=fail_once):
            with self.assertRaisesRegex(
                    tool.Refuse,'INSTALL_FAILED_ORIGINAL_RUNTIME_VERIFIED'):
                tool.install()
        self.assertEqual(attempts,[True,False])
        self.assertEqual((self.base/TARGET).read_bytes(),self.old)
        receipts=list(self.backups.glob('*/receipt.json'))
        self.assertEqual(len(receipts),1)
        self.assertEqual(json.loads(receipts[0].read_text())['phase'],
                         'ORIGINAL_RUNTIME_VERIFIED')

    def test_bad_or_unknown_installed_sources_refuse(self):
        addon=self.base/TARGET
        addon.write_bytes(b'#owner custom addon')
        with self.assertRaisesRegex(
                tool.Refuse,'UNKNOWN_OWNER_EDITED_INSTALLED_SOURCE'):
            tool.check()
        self.assertFalse(list(self.backups.iterdir()))
        addon.write_bytes(self.old)
        (self.base/WORKER).write_bytes(b'#not reviewed')
        with self.assertRaisesRegex(tool.Refuse,
                                    'INLINE_WORKER_SOURCE_NOT_REVIEWED'):
            tool.check()

    def test_owner_edit_after_install_blocks_rollback(self):
        receipt=tool.install()['receipt']
        (self.base/TARGET).write_bytes(b'#owner changes')
        with self.assertRaisesRegex(tool.Refuse,
                                    'OWNER_EDIT_OR_MODE_REFUSE_RESTORE'):
            tool.rollback(receipt)
        self.assertEqual((self.base/TARGET).read_bytes(),b'#owner changes')

    def test_private_receipt_backup_corruption_refuses(self):
        receipt=Path(tool.install()['receipt'])
        (receipt.parent/'original_0.py').write_bytes(b'#bad backup')
        with self.assertRaisesRegex(tool.Refuse,'PRIVATE_BACKUP_CORRUPTED'):
            tool.rollback(str(receipt))
        self.assertEqual((self.base/TARGET).read_bytes(),self.new)

    def test_python39_and_only_one_Klipper_optional_module(self):
        self.assertTrue(ast.parse(FILE.read_text(),feature_version=(3,9)).body)
        self.assertEqual(len(tool.SOURCES),1)
        self.assertEqual(tool.SOURCES[0][1],TARGET)
        self.assertNotIn('printer.cfg',repr(tool.SOURCES))
        self.assertNotIn(WORKER,repr(tool.SOURCES))


class StatusGuardTests(unittest.TestCase):
    def setUp(self):
        self.config={'auto_xy_gate':{},'auto_xy_ratos_handoff_rc16':{},
                     'auto_xy_postprint_rc16':{},
                     'gcode_macro END_PRINT':{},
                     'gcode_macro AUTO_XY_POSTPRINT_NEXT_ON':{},
                     'gcode_macro AUTO_XY_POSTPRINT_NEXT_OFF':{},
                     'gcode_macro AUTO_XY_POSTPRINT_STATUS':{},
                     'heater_bed':{'control':'pid'}}
        self.data={
            'configfile':{'config':self.config},
            'print_stats':{'state':'complete'},
            'virtual_sdcard':{
                'is_active':False,'file_path':'last_completed.gcode'},
            'gcode_macro _VAOC':{'is_started':False},
            'auto_xy_ratos_handoff_rc16':{
                'enabled':True,'armed':True,'busy':False,
                'sd_api_guarded':True,'resume_api_guarded':True},
            'save_variables':{'variables':{
                'auto_xy_v2_fault':0,'auto_xy_v2_in_progress':0}}
        }
        self.post={'enabled':True,'hook_installed':True,
                   'ready_phase':'INLINE_COMMAND_ARMED',
                   'inline_command_registered':True,
                   'replaces_end_print':False,
                   'replaces_finish_gate':False,
                   'cancel_entry_guard_healthy':True,
                   'next_print_armed':False,
                   'active_postprint_session':False,
                   'owner_mechanical_clearance_ack':False,
                   'terminal_position_proof':'SIGNED_INLINE_ANCHOR_V2'}
        def getter(path):
            if path=='/printer/info':return {'state':'ready'}
            if path.endswith('?auto_xy_postprint_rc16'):
                return {'status':{'auto_xy_postprint_rc16':self.post}}
            return {'status':self.data}
        self.io=patch.object(tool,'_http',side_effect=getter)
        self.io.start()
        self.addCleanup(self.io.stop)

    def test_finished_inactive_selected_filename_is_not_printing(self):
        self.assertEqual(tool.runtime(expect_footer_fix=False)['status'],
                         'INLINE_RUNTIME_IDLE_PROTECTED')
        self.assertEqual(tool.runtime(expect_footer_fix=True)['status'],
                         'SIGNED_TERMINAL_RUNTIME_IDLE_PROTECTED')

    def test_current_previous_runtime_without_loaded_marker_refuses_new(self):
        self.post.pop('terminal_position_proof')
        with self.assertRaisesRegex(
                tool.Refuse,'NEW_SIGNED_TERMINAL_GUARD_NOT_LOADED'):
            tool.runtime(expect_footer_fix=True)
        self.assertEqual(tool.runtime(expect_footer_fix=False)['status'],
                         'INLINE_RUNTIME_IDLE_PROTECTED')

    def test_active_paused_error_and_armed_rejected(self):
        for state in ('printing','paused','error'):
            with self.subTest(state=state):
                self.data['print_stats']['state']=state
                with self.assertRaisesRegex(
                        tool.Refuse,'ACTIVE_OR_UNKNOWN_PRINT_STATS'):
                    tool.runtime()
        self.data['print_stats']['state']='complete'
        self.data['virtual_sdcard']['is_active']=True
        with self.assertRaisesRegex(tool.Refuse,'ACTIVE_VIRTUAL_SD_FILE'):
            tool.runtime()
        self.data['virtual_sdcard']['is_active']=False
        self.post['next_print_armed']=True
        with self.assertRaisesRegex(tool.Refuse,'POSTPRINT_NOT_DISARMED'):
            tool.runtime()

    def test_real_restart_argv_no_sudo_n_and_new_generation_required(self):
        called=[]
        def fake(args,**kw):
            called.append((args,kw))
            return CompletedProcess(args,0,b'',b'')
        fresh={'MainPID':'202','InvocationID':'b'*32,
               'ActiveState':'active','SubState':'running'}
        with patch.object(tool.shutil,'which',
                          side_effect=lambda x:'/usr/bin/'+x),\
             patch.object(tool.subprocess,'run',side_effect=fake),\
             patch.object(tool,'_systemd_props',side_effect=[fresh,fresh]),\
             patch.object(tool,'runtime',return_value={
                 'status':'SIGNED_TERMINAL_RUNTIME_IDLE_PROTECTED'}),\
             patch.object(tool.time,'sleep',return_value=None):
            tool._restart({'MainPID':'101','InvocationID':'a'*32},
                          expect_footer_fix=True)
        self.assertEqual(called[0][0],
           ['/usr/bin/sudo','/usr/bin/systemctl','restart','klipper'])
        self.assertNotIn('-n',called[0][0])
        self.assertIsNone(called[0][1]['stdin'])

if __name__=='__main__':
    unittest.main()
