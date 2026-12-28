"""AutoXY RC16 reset-token two-Python-file supervised patch, offline tests.

No Moonraker, Klipper, sudo, camera, G-code, heaters, motor or network is
contacted. Exact real reviewed Git-blobs are read in disposable temp dirs.
"""
import ast
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from subprocess import CompletedProcess

ROOT=Path(__file__).resolve().parents[1]
SCRIPT=ROOT/'scripts/rc16_postprint_sdreset_two_file_patch.py'
spec=importlib.util.spec_from_file_location('rc16_reset_token_patch',SCRIPT)
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

class PatchFilesAcceptance(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name)
        self.klipper=root/'auto_xy/klipper'
        self.klipper.mkdir(parents=True)
        self.backups=root/'private'
        self.backups.mkdir()
        self.old_base,self.old_backups=m.BASE,m.BACKUPS
        m.BASE,m.BACKUPS=self.klipper,self.backups
        self.addCleanup(setattr,m,'BASE',self.old_base)
        self.addCleanup(setattr,m,'BACKUPS',self.old_backups)
        self.orig={}
        self.cand={}
        for original,dest,old,new in m.SOURCES:
            orig_name=original.replace('_sdreset_rc16','').replace('_postprint.py','_postprint.py')
            # The original reviewed files are canonical frozen source paths.
            if dest=='auto_xy_ratos_handoff_rc16.py':
                origin='src/auto_xy_ratos_handoff_rc16_postprint.py'
            else:
                origin='src/auto_xy_postprint_rc16.py'
            olddata=(ROOT/origin).read_bytes()
            newdata=(ROOT/original).read_bytes()
            self.assertEqual(m.git_blob(olddata),old)
            self.assertEqual(m.git_blob(newdata),new)
            self.orig[dest]=olddata
            self.cand[dest]=newdata
            (self.klipper/dest).write_bytes(olddata)
        self.check_patch=patch.object(m,'runtime',return_value={
            'status':'ORIGINAL_V23_RUNTIME_IDLE_PROTECTED'})
        self.get_new=patch.object(m,'_new_candidates',return_value=self.cand)
        self.auth_patch=patch.object(m,'_tty_sudo',return_value=None)
        self.service_patch=patch.object(m,'_systemd_props',return_value={
            'MainPID':'100','InvocationID':'a'*32,
            'ActiveState':'active','SubState':'running'})
        self.restart_patch=patch.object(m,'_restart',return_value={
            'status':'ORIGINAL_V23_RUNTIME_IDLE_PROTECTED'})
        for pt in (self.check_patch,self.get_new,self.auth_patch,
                   self.service_patch,self.restart_patch):
            pt.start()
            self.addCleanup(pt.stop)
        self.spare=root/'private_saved_offsets.cfg'
        self.spare.write_bytes(b'ORIGINAL_NOZZLE_OFFSETS_PRIVATE_UNTOUCHED')
        self.printer_cfg=root/'printer.cfg'
        self.printer_cfg.write_bytes(
            b'[heater_bed]\n#*# control = pid\n#*# Z offset=private\n')

    def test_python39_and_exact_immutable_git_blob_pins(self):
        self.assertTrue(ast.parse(SCRIPT.read_text(),
                                  feature_version=(3,9)).body)
        self.assertEqual(len(m.SOURCES),2)

    def test_read_only_source_check_no_backups_no_restart(self):
        self.assertEqual(m.check()['status'],
                         'READY_FOR_SUPERVISED_RESET_PATCH')
        self.assertEqual(list(self.backups.iterdir()),[])
        for dest,data in self.orig.items():
            self.assertEqual((self.klipper/dest).read_bytes(),data)

    def test_two_file_atomic_patch_private_receipt_exact_rollback(self):
        installed=m.install()
        self.assertEqual(installed['status'],'NEW_RUNTIME_VERIFIED')
        self.assertFalse(installed['physical_printer_tested'])
        for dest,data in self.cand.items():
            self.assertEqual((self.klipper/dest).read_bytes(),data)
        self.assertEqual(self.spare.read_bytes(),
                         b'ORIGINAL_NOZZLE_OFFSETS_PRIVATE_UNTOUCHED')
        self.assertIn(b'#*# control = pid',self.printer_cfg.read_bytes())
        receipt=Path(installed['receipt'])
        self.assertEqual(receipt.stat().st_mode & 0o777,0o600)
        self.assertEqual(receipt.parent.stat().st_mode & 0o777,0o700)
        self.assertEqual(m.check()['status'],
                         'RESET_PATCH_ALREADY_PRESENT')
        restored=m.rollback(str(receipt))
        self.assertEqual(restored['status'],'ORIGINAL_RUNTIME_VERIFIED')
        for dest,data in self.orig.items():
            self.assertEqual((self.klipper/dest).read_bytes(),data)
        self.assertEqual(m.check()['status'],
                         'READY_FOR_SUPERVISED_RESET_PATCH')

    def test_first_restart_failure_recovers_both_exact_originals(self):
        attempts=[]
        def maybe_restart(before):
            attempts.append(before)
            if len(attempts)==1:
                raise m.Refuse('SERVICE_RESTART_EXIT_NONZERO')
            return {'status':'ORIGINAL_V23_RUNTIME_IDLE_PROTECTED'}
        with patch.object(m,'_restart',side_effect=maybe_restart):
            with self.assertRaisesRegex(m.Refuse,
                'INSTALL_FAILED_ORIGINAL_RUNTIME_VERIFIED'):
                m.install()
        self.assertEqual(len(attempts),2)
        for dest,data in self.orig.items():
            self.assertEqual((self.klipper/dest).read_bytes(),data)
        receipts=list(self.backups.glob('*/receipt.json'))
        self.assertEqual(len(receipts),1)
        self.assertEqual(json.loads(receipts[0].read_text())['phase'],
                         'ORIGINAL_RUNTIME_VERIFIED')

    def test_unknown_original_source_refuses_without_modification(self):
        (self.klipper/m.SOURCES[0][1]).write_bytes(b'private edited code')
        with self.assertRaisesRegex(m.Refuse,
                                   'UNKNOWN_OWNER_EDITED_INSTALLED_SOURCE'):
            m.install()
        self.assertEqual(list(self.backups.iterdir()),[])

    def test_recover_after_partial_write_crash_using_private_receipt(self):
        installed=m.install()
        receipt=Path(installed['receipt'])
        data=json.loads(receipt.read_text())
        data['phase']='BACKUP_COMPLETE'
        receipt.write_text(json.dumps(data))
        # One module already restored, one remains new, as if interrupted.
        src,dest,old,new=m.SOURCES[0]
        (self.klipper/dest).write_bytes(self.orig[dest])
        restored=m.rollback(str(receipt))
        self.assertEqual(restored['status'],'ORIGINAL_RUNTIME_VERIFIED')
        for dest,data in self.orig.items():
            self.assertEqual((self.klipper/dest).read_bytes(),data)

    def test_rollback_refuses_owner_modification(self):
        installed=m.install()
        dest=m.SOURCES[1][1]
        (self.klipper/dest).write_bytes(b'owner changed code')
        with self.assertRaisesRegex(m.Refuse,
                                   'OWNER_EDIT_OR_MODE_REFUSE_RESTORE'):
            m.rollback(installed['receipt'])
        self.assertEqual((self.klipper/dest).read_bytes(),b'owner changed code')

    def test_rollback_private_source_corruption_refused(self):
        installed=m.install()
        receipt=Path(installed['receipt'])
        (receipt.parent/'original_0.py').write_bytes(b'broken private backup')
        with self.assertRaisesRegex(m.Refuse,'PRIVATE_BACKUP_CORRUPTED'):
            m.rollback(str(receipt))
        self.assertEqual((self.klipper/m.SOURCES[0][1]).read_bytes(),
                         self.cand[m.SOURCES[0][1]])

    def test_no_unsafe_receipt_path_accepted(self):
        installed=m.install()
        with self.assertRaisesRegex(m.Refuse,'UNREVIEWED_RECEIPT_PATH'):
            m.rollback('/tmp/randomreceipt.json')


class RuntimeAndSudoAcceptance(unittest.TestCase):
    def test_original_mainsail_idle_fail_closed_even_if_filename_selected(self):
        conf={'auto_xy_gate':{},'auto_xy_ratos_handoff_rc16':{},
              'auto_xy_postprint_rc16':{},
              'gcode_macro END_PRINT':{},
              'gcode_macro AUTO_XY_POSTPRINT_NEXT_ON':{},
              'gcode_macro AUTO_XY_POSTPRINT_NEXT_OFF':{},
              'gcode_macro AUTO_XY_POSTPRINT_STATUS':{},
              'heater_bed':{'control':'pid'}}
        obj={
            'configfile':{'config':conf},
            'print_stats':{'state':'complete'},
            'virtual_sdcard':{'is_active':False,'file_path':''},
            'gcode_macro _VAOC':{'is_started':False},
            'auto_xy_ratos_handoff_rc16':{
                'enabled':True,'armed':True,'busy':False,
                'sd_api_guarded':True,'resume_api_guarded':True},
            'save_variables':{'variables':{
                'auto_xy_v2_fault':0,'auto_xy_v2_in_progress':0}},
        }
        post={
            'enabled':True,'hook_installed':True,
            'ready_phase':'HANDLERS_ARMED',
            'cancel_entry_guard_healthy':True,
            'next_print_armed':False,'active_postprint_session':False,
            'owner_mechanical_clearance_ack':False}
        def get(path):
            if path=='/printer/info':
                return {'state':'ready'}
            if path.endswith('?auto_xy_postprint_rc16'):
                return {'status':{'auto_xy_postprint_rc16':post}}
            return {'status':obj}
        with patch.object(m,'_http',side_effect=get):
            self.assertEqual(m.runtime()['status'],
                             'ORIGINAL_V23_RUNTIME_IDLE_PROTECTED')
            obj['virtual_sdcard']['file_path']='selected.gcode'
            with self.assertRaisesRegex(m.Refuse,'SELECTED_OR_ACTIVE_SD_FILE'):
                m.runtime()
            obj['virtual_sdcard']['file_path']=''
            post['next_print_armed']=True
            with self.assertRaisesRegex(m.Refuse,'POSTPRINT_NOT_DISARMED'):
                m.runtime()

    def test_real_interactive_sudo_command_does_not_use_noninteractive_n(self):
        from subprocess import CompletedProcess
        called=[]
        def fake_subprocess(cmd,**kwargs):
            called.append((cmd,kwargs))
            return CompletedProcess(cmd,0,b'',b'')
        with patch.object(m.os,'isatty',return_value=True),\
             patch.object(m.shutil,'which',side_effect=lambda x:'/usr/bin/'+x),\
             patch.object(m.subprocess,'run',side_effect=fake_subprocess):
            m._tty_sudo()
        self.assertEqual(called[0][0],['/usr/bin/sudo','-v'])
        self.assertIsNone(called[0][1]['stdin'])

    def test_actual_service_restart_uses_owner_interactive_command_and_fresh_service(self):
        sequence=[
            {'MainPID':'101','InvocationID':'b'*32,
             'ActiveState':'active','SubState':'running'},
            {'MainPID':'101','InvocationID':'b'*32,
             'ActiveState':'active','SubState':'running'}]
        commands=[]
        def exec_command(args,**kwargs):
            commands.append((args,kwargs))
            return CompletedProcess(args,0,b'',b'')
        with patch.object(m.shutil,'which',
                          side_effect=lambda x:'/usr/bin/'+x),\
             patch.object(m.subprocess,'run',side_effect=exec_command),\
             patch.object(m,'_systemd_props',side_effect=sequence),\
             patch.object(m,'runtime',return_value={'status':'VERIFIED'}),\
             patch.object(m.time,'sleep',return_value=None):
            result=m._restart({'MainPID':'100','InvocationID':'a'*32})
        self.assertEqual(result['status'],'VERIFIED')
        self.assertEqual(commands[0][0],
            ['/usr/bin/sudo','/usr/bin/systemctl','restart','klipper'])
        self.assertNotIn('-n',commands[0][0])
        self.assertIsNone(commands[0][1]['stdin'])
        self.assertIsNone(commands[0][1]['stdout'])
        self.assertIsNone(commands[0][1]['stderr'])

    def test_zero_exit_without_new_generation_fails_closed(self):
        old={'MainPID':'100','InvocationID':'a'*32,
             'ActiveState':'active','SubState':'running'}
        with patch.object(m.shutil,'which',
                          side_effect=lambda x:'/usr/bin/'+x),\
             patch.object(m.subprocess,'run',
                          return_value=CompletedProcess(['restart'],0,b'',b'')),\
             patch.object(m,'_systemd_props',return_value=old),\
             patch.object(m,'STARTUP_TIMEOUT',0.001),\
             patch.object(m.time,'sleep',return_value=None):
            with self.assertRaisesRegex(
                    m.Refuse,'NEW_KLIPPER_SERVICE_GENERATION_NOT_VERIFIED'):
                m._restart(old)

    def test_missing_tty_refuses_without_sudo(self):
        with patch.object(m.os,'isatty',return_value=False),\
             patch.object(m.subprocess,'run',
                          side_effect=AssertionError('MUST_NOT_RUN')):
            with self.assertRaisesRegex(m.Refuse,'INTERACTIVE_SUDO_TTY_REQUIRED'):
                m._tty_sudo()

if __name__=='__main__':
    unittest.main()
