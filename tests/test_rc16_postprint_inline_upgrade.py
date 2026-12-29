"""Fully transactional inline postprint upgrade — off-printer acceptance.

The owner printer is never contacted. Real source files and private backups
are copied into disposable directories; Moonraker/sudo/systemctl are mocked.
"""
import ast
from pathlib import Path
import importlib.util
import json
import sys
import tempfile
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
SCRIPT=ROOT/'scripts/rc16_postprint_inline_upgrade.py'
spec=importlib.util.spec_from_file_location('inline_install_test',SCRIPT)
tool=importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

ORIGINAL={
 'klipper/auto_xy_postprint_rc16.py':'src/auto_xy_postprint_rc16.py',
 'workers/rc16_postprint_terminal_lab.py':
     'src/tools/rc16_postprint_terminal_m73_rc16.py'
}

class UpgradeTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.base=self.root/'auto_xy'
        for sub in ('klipper','workers'):
            (self.base/sub).mkdir(parents=True)
        self.backups=self.root/'private'
        self.backups.mkdir()
        self.old_base,self.old_backups=tool.BASE,tool.BACKUPS
        tool.BASE,tool.BACKUPS=self.base,self.backups
        self.addCleanup(setattr,tool,'BASE',self.old_base)
        self.addCleanup(setattr,tool,'BACKUPS',self.old_backups)
        self.old={}
        self.new={}
        handoff=(ROOT/'src/auto_xy_ratos_handoff_rc16_postprint.py').read_bytes()
        (self.base/'klipper/auto_xy_ratos_handoff_rc16.py').write_bytes(handoff)
        self.assertIn(tool.git_blob(handoff),tool.HANDOFF_BLOBS)
        for source,dest,old_blob,new_blob in tool.SOURCES:
            old=(ROOT/ORIGINAL[dest]).read_bytes()
            new=(ROOT/source).read_bytes()
            self.assertEqual(tool.git_blob(old),old_blob)
            self.assertEqual(tool.git_blob(new),new_blob)
            self.old[dest]=old
            self.new[dest]=new
            (self.base/dest).write_bytes(old)
        self.owner=self.root/'saved_nozzle_offsets.cfg'
        self.owner.write_bytes(b'OWNER XY CALIBRATION DO NOT TOUCH')
        self.cfg=self.root/'printer.cfg'
        self.cfg.write_bytes(
           b'[heater_bed]\n'
           b'#*# <---------------------- SAVE_CONFIG ---------------------->\n'
           b'#*# [heater_bed]\n#*# control = pid\n'
           b'#*# pid_Kp = 55\n#*# z_offset = private\n')
        self.real_runtime=tool.runtime
        self.real_restart=tool._restart
        self.mocks=[
            patch.object(tool,'runtime',
                  side_effect=lambda expect_inline=False:{
                    'status':'INLINE_RUNTIME_IDLE_PROTECTED' if expect_inline
                    else 'ORIGINAL_V23_RUNTIME_IDLE_PROTECTED'}),
            patch.object(tool,'_systemd_props',return_value={
                'MainPID':'100','InvocationID':'a'*32,
                'ActiveState':'active','SubState':'running'}),
            patch.object(tool,'_restart',
                  side_effect=lambda old,expect_inline=False:{
                    'status':'INLINE_RUNTIME_IDLE_PROTECTED' if expect_inline
                    else 'ORIGINAL_V23_RUNTIME_IDLE_PROTECTED'}),
            patch.object(tool,'_tty_sudo',return_value=None),
            patch.object(tool,'_new_candidates',return_value=self.new),
        ]
        for mock in self.mocks:
            mock.start()
            self.addCleanup(mock.stop)

    def test_source_only_readonly_check(self):
        before=tool.check()
        self.assertEqual(before['status'],'READY_FOR_SUPERVISED_INLINE_UPGRADE')
        self.assertEqual(list(self.backups.iterdir()),[])
        for dest,old in self.old.items():
            self.assertEqual((self.base/dest).read_bytes(),old)

    def test_2_file_upgrade_and_exact_private_receipt_restore(self):
        receipt=tool.install()
        self.assertEqual(receipt['status'],'NEW_RUNTIME_VERIFIED')
        self.assertFalse(receipt['physical_printer_tested'])
        for dest,new in self.new.items():
            self.assertEqual((self.base/dest).read_bytes(),new)
        self.assertEqual(tool.check()['status'],
                         'INLINE_UPGRADE_ALREADY_PRESENT')
        private=Path(receipt['receipt'])
        self.assertEqual(private.stat().st_mode&0o777,0o600)
        self.assertEqual(private.parent.stat().st_mode&0o777,0o700)
        result=tool.rollback(str(private))
        self.assertEqual(result['status'],'ORIGINAL_RUNTIME_VERIFIED')
        for dest,old in self.old.items():
            self.assertEqual((self.base/dest).read_bytes(),old)
        self.assertEqual(self.owner.read_bytes(),b'OWNER XY CALIBRATION DO NOT TOUCH')
        self.assertIn(b'#*# control = pid',self.cfg.read_bytes())

    def test_restart_refusal_restores_original_sources(self):
        attempts=[]
        def fail_once(old,expect_inline=False):
            attempts.append(expect_inline)
            if len(attempts)==1:
                raise tool.Refuse('RESTART_DID_NOT_RELOAD_KLIPPER')
            return {'status':'ORIGINAL_V23_RUNTIME_IDLE_PROTECTED'}
        with patch.object(tool,'_restart',side_effect=fail_once):
            with self.assertRaisesRegex(tool.Refuse,'INSTALL_FAILED_ORIGINAL_RUNTIME_VERIFIED'):
                tool.install()
        self.assertEqual(attempts,[True,False])
        for dest,old in self.old.items():
            self.assertEqual((self.base/dest).read_bytes(),old)

    def test_existing_pr58_handoff_supported_without_overwriting_it(self):
        path=self.base/'klipper/auto_xy_ratos_handoff_rc16.py'
        reviewed=(ROOT/'src/auto_xy_ratos_handoff_rc16_postprint_sdreset_rc16.py').read_bytes()
        self.assertIn(tool.git_blob(reviewed),tool.HANDOFF_BLOBS)
        path.write_bytes(reviewed)
        self.assertEqual(tool.check()['status'],
                         'READY_FOR_SUPERVISED_INLINE_UPGRADE')
        tool.install()
        self.assertEqual(path.read_bytes(),reviewed)

    def test_exact_owner_pr58_addon_plus_pr57_worker_passes_readonly(self):
        # These are the three real source Git blobs the owner just measured.
        handoff=self.base/'klipper/auto_xy_ratos_handoff_rc16.py'
        pr58_handoff=(ROOT/'src/auto_xy_ratos_handoff_rc16_postprint_sdreset_rc16.py').read_bytes()
        addon=self.base/'klipper/auto_xy_postprint_rc16.py'
        pr58_addon=(ROOT/'src/auto_xy_postprint_rc16_sdreset_rc16.py').read_bytes()
        self.assertEqual(tool.git_blob(pr58_handoff),
                         '71cc8cea1655fa0c76c3a32f929519067352f914')
        self.assertEqual(tool.git_blob(pr58_addon),
                         'd82cea1b3d8f1273a728b8089bb25298563a5b95')
        self.assertEqual(tool.git_blob(
            (self.base/'workers/rc16_postprint_terminal_lab.py').read_bytes()),
            'bff64e494cf4380bb482f1fe8178986775a12289')
        handoff.write_bytes(pr58_handoff)
        addon.write_bytes(pr58_addon)
        result=tool.check()
        self.assertEqual(result['status'],'READY_FOR_SUPERVISED_INLINE_UPGRADE')
        self.assertFalse(result['changes_made'])
        self.assertEqual(list(self.backups.iterdir()),[])
        self.assertEqual(addon.read_bytes(),pr58_addon)

    def test_exact_pr58_addon_install_receipt_and_rollback_is_lossless(self):
        handoff=self.base/'klipper/auto_xy_ratos_handoff_rc16.py'
        pr58_handoff=(ROOT/'src/auto_xy_ratos_handoff_rc16_postprint_sdreset_rc16.py').read_bytes()
        addon=self.base/'klipper/auto_xy_postprint_rc16.py'
        pr58_addon=(ROOT/'src/auto_xy_postprint_rc16_sdreset_rc16.py').read_bytes()
        handoff.write_bytes(pr58_handoff)
        addon.write_bytes(pr58_addon)
        original_priv=self.owner.read_bytes()
        original_cfg=self.cfg.read_bytes()
        receipt=tool.install()
        self.assertEqual(receipt['status'],'NEW_RUNTIME_VERIFIED')
        self.assertEqual(addon.read_bytes(),
                         self.new['klipper/auto_xy_postprint_rc16.py'])
        private=Path(receipt['receipt'])
        meta=json.loads(private.read_text())
        entry=meta['files']['klipper/auto_xy_postprint_rc16.py']
        self.assertEqual(entry['original_blob'],
                         'd82cea1b3d8f1273a728b8089bb25298563a5b95')
        self.assertEqual((private.parent/'original_0.py').read_bytes(),pr58_addon)
        self.assertEqual(tool.rollback(str(private))['status'],
                         'ORIGINAL_RUNTIME_VERIFIED')
        self.assertEqual(addon.read_bytes(),pr58_addon)
        self.assertEqual(handoff.read_bytes(),pr58_handoff)
        self.assertEqual(self.owner.read_bytes(),original_priv)
        self.assertEqual(self.cfg.read_bytes(),original_cfg)
        self.assertEqual(tool.check()['status'],
                         'READY_FOR_SUPERVISED_INLINE_UPGRADE')

    def test_exact_pr58_addon_failed_restart_restores_pr58_not_v23(self):
        addon=self.base/'klipper/auto_xy_postprint_rc16.py'
        pr58=(ROOT/'src/auto_xy_postprint_rc16_sdreset_rc16.py').read_bytes()
        addon.write_bytes(pr58)
        calls=[]
        def restart(old,expect_inline=False):
            calls.append(expect_inline)
            if len(calls)==1:
                raise tool.Refuse('SIMULATED_NEW_RUNTIME_NOT_READY')
            return {'status':'ORIGINAL_V23_RUNTIME_IDLE_PROTECTED'}
        with patch.object(tool,'_restart',side_effect=restart):
            with self.assertRaisesRegex(
                    tool.Refuse,'INSTALL_FAILED_ORIGINAL_RUNTIME_VERIFIED'):
                tool.install()
        self.assertEqual(calls,[True,False])
        self.assertEqual(addon.read_bytes(),pr58)
        receipts=list(self.backups.glob('inline-two-files-*/receipt.json'))
        self.assertEqual(len(receipts),1)
        doc=json.loads(receipts[0].read_text())
        self.assertEqual(doc['phase'],'ORIGINAL_RUNTIME_VERIFIED')
        self.assertEqual(doc['files']['klipper/auto_xy_postprint_rc16.py']['original_blob'],
                         'd82cea1b3d8f1273a728b8089bb25298563a5b95')

    def test_unknown_addon_or_modified_private_backup_still_refused(self):
        addon=self.base/'klipper/auto_xy_postprint_rc16.py'
        addon.write_bytes(b'# owner edited addon')
        with self.assertRaisesRegex(tool.Refuse,'UNKNOWN_OWNER_EDITED_INSTALLED_SOURCE'):
            tool.check()
        self.assertEqual(list(self.backups.iterdir()),[])
        addon.write_bytes((ROOT/'src/auto_xy_postprint_rc16_sdreset_rc16.py').read_bytes())
        receipt=tool.install()
        private=Path(receipt['receipt'])
        (private.parent/'original_0.py').write_bytes(
            (ROOT/'src/auto_xy_postprint_rc16.py').read_bytes())
        with self.assertRaisesRegex(tool.Refuse,'PRIVATE_BACKUP_CORRUPTED'):
            tool.rollback(str(private))
        self.assertEqual(addon.read_bytes(),
                         self.new['klipper/auto_xy_postprint_rc16.py'])

    def test_owner_edited_worker_or_handoff_refused_without_writes(self):
        target=self.base/'workers/rc16_postprint_terminal_lab.py'
        target.write_bytes(b'owner custom worker')
        with self.assertRaisesRegex(tool.Refuse,'UNKNOWN_OWNER_EDITED_INSTALLED_SOURCE'):
            tool.check()
        self.assertFalse(list(self.backups.iterdir()))
        target.write_bytes(self.old['workers/rc16_postprint_terminal_lab.py'])
        (self.base/'klipper/auto_xy_ratos_handoff_rc16.py').write_bytes(
            b'unknown PR58 or user change')
        with self.assertRaisesRegex(tool.Refuse,'PROTECTED_HANDOFF_SOURCE_NOT_REVIEWED'):
            tool.check()
        self.assertFalse(list(self.backups.iterdir()))

    def test_partial_receipt_rollback_and_owner_edit_block(self):
        issued=tool.install()
        receipt=Path(issued['receipt'])
        current=json.loads(receipt.read_text())
        current['phase']='BACKUP_COMPLETE'
        receipt.write_text(json.dumps(current))
        addon='klipper/auto_xy_postprint_rc16.py'
        (self.base/addon).write_bytes(self.old[addon])
        restored=tool.rollback(str(receipt))
        self.assertEqual(restored['status'],'ORIGINAL_RUNTIME_VERIFIED')
        for dest,old in self.old.items():
            self.assertEqual((self.base/dest).read_bytes(),old)
        new=tool.install()
        target=self.base/'klipper/auto_xy_postprint_rc16.py'
        target.write_bytes(b'owner edit')
        with self.assertRaisesRegex(tool.Refuse,'OWNER_EDIT_OR_MODE_REFUSE_RESTORE'):
            tool.rollback(new['receipt'])
        self.assertEqual(target.read_bytes(),b'owner edit')

    def test_invalid_backup_cannot_be_used(self):
        installed=tool.install()
        receipt=Path(installed['receipt'])
        (receipt.parent/'original_0.py').write_bytes(b'bad backup')
        with self.assertRaisesRegex(tool.Refuse,'PRIVATE_BACKUP_CORRUPTED'):
            tool.rollback(str(receipt))
        self.assertEqual((self.base/tool.SOURCES[0][1]).read_bytes(),
                         self.new[tool.SOURCES[0][1]])

    def test_real_loaded_status_verifies_inline_ownership_and_heater_pid(self):
        cfg={'auto_xy_gate':{},'auto_xy_ratos_handoff_rc16':{},
             'auto_xy_postprint_rc16':{},
             'gcode_macro END_PRINT':{},
             'gcode_macro AUTO_XY_POSTPRINT_NEXT_ON':{},
             'gcode_macro AUTO_XY_POSTPRINT_NEXT_OFF':{},
             'gcode_macro AUTO_XY_POSTPRINT_STATUS':{},
             'heater_bed':{'control':'pid'}}
        status={
            'configfile':{'config':cfg},
            'print_stats':{'state':'complete'},
            'virtual_sdcard':{'is_active':False,'file_path':''},
            'gcode_macro _VAOC':{'is_started':False},
            'auto_xy_ratos_handoff_rc16':{
                'enabled':True,'armed':True,'busy':False,
                'sd_api_guarded':True,'resume_api_guarded':True},
            'save_variables':{'variables':{
                'auto_xy_v2_fault':0,'auto_xy_v2_in_progress':0}}
        }
        post={'enabled':True,'hook_installed':True,
              'ready_phase':'INLINE_COMMAND_ARMED',
              'inline_command_registered':True,
              'replaces_end_print':False,
              'replaces_finish_gate':False,
              'cancel_entry_guard_healthy':True,
              'next_print_armed':False,'active_postprint_session':False,
              'owner_mechanical_clearance_ack':False}
        def fake_http(route):
            if route=='/printer/info':return {'state':'ready'}
            if route.endswith('?auto_xy_postprint_rc16'):
                return {'status':{'auto_xy_postprint_rc16':post}}
            return {'status':status}
        with patch.object(tool,'_http',side_effect=fake_http):
            self.assertEqual(self.real_runtime(expect_inline=True)['status'],
                             'INLINE_RUNTIME_IDLE_PROTECTED')
            post['replaces_end_print']=True
            with self.assertRaisesRegex(
                  tool.Refuse,'INLINE_NATIVE_END_PRINT_OWNERSHIP_NOT_VERIFIED'):
                self.real_runtime(expect_inline=True)
            post['replaces_end_print']=False
            status['virtual_sdcard']['file_path']='printed_file.gcode'
            with self.assertRaisesRegex(
                    tool.Refuse,'SELECTED_OR_ACTIVE_SD_FILE'):
                self.real_runtime(expect_inline=True)
            status['virtual_sdcard']['file_path']=''
            del cfg['heater_bed']['control']
            with self.assertRaisesRegex(
                    tool.Refuse,'HEATER_BED_SAVED_PID_CONTROL_NOT_LOADED'):
                self.real_runtime(expect_inline=True)

    def test_interactive_restart_uses_required_sudo_without_minus_n(self):
        from subprocess import CompletedProcess
        new={'MainPID':'222','InvocationID':'b'*32,
             'ActiveState':'active','SubState':'running'}
        commands=[]
        def run(args,**kwargs):
            commands.append((args,kwargs))
            return CompletedProcess(args,0,b'',b'')
        with patch.object(tool.shutil,'which',
                    side_effect=lambda name:'/usr/bin/'+name),\
             patch.object(tool.subprocess,'run',side_effect=run),\
             patch.object(tool,'_systemd_props',side_effect=[new,new]),\
             patch.object(tool,'runtime',return_value={'status':'INLINE_RUNTIME_IDLE_PROTECTED'}),\
             patch.object(tool.time,'sleep',return_value=None):
            result=self.real_restart(
                {'MainPID':'100','InvocationID':'a'*32},
                expect_inline=True)
        self.assertEqual(result['status'],'INLINE_RUNTIME_IDLE_PROTECTED')
        self.assertEqual(commands[0][0],
            ['/usr/bin/sudo','/usr/bin/systemctl','restart','klipper'])
        self.assertNotIn('-n',commands[0][0])
        self.assertIsNone(commands[0][1]['stdin'])
        self.assertIsNone(commands[0][1]['stdout'])
        self.assertIsNone(commands[0][1]['stderr'])

    def test_python39_and_only_2_targets_untouched_printer_config(self):
        self.assertTrue(ast.parse(SCRIPT.read_text(),feature_version=(3,9)).body)
        self.assertEqual({row[1] for row in tool.SOURCES},
           {'klipper/auto_xy_postprint_rc16.py',
            'workers/rc16_postprint_terminal_lab.py'})
        self.assertNotIn('printer.cfg',repr(tool.SOURCES))
        self.assertNotIn('auto_xy_gate.py',repr(tool.SOURCES))
        self.assertNotIn('auto_xy_ratos_handoff_rc16.py',repr(tool.SOURCES))

if __name__=='__main__':
    unittest.main()
