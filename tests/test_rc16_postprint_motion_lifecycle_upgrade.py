"""Exact-source 2-file postprint start lifecycle upgrade, offline only."""
import ast
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from subprocess import CompletedProcess

ROOT=Path(__file__).resolve().parents[1]
SCRIPT=ROOT/'scripts/rc16_postprint_motion_lifecycle_upgrade.py'
spec=importlib.util.spec_from_file_location('rc16_motion_install',SCRIPT)
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
ADDON='klipper/auto_xy_postprint_rc16.py'
WORKER='workers/rc16_postprint_terminal_lab.py'

class Transaction(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        root=Path(t.name)
        self.base=root/'auto_xy'
        (self.base/'klipper').mkdir(parents=True)
        (self.base/'workers').mkdir(parents=True)
        self.backups=root/'receipts'
        self.backups.mkdir()
        oldbase,oldbackups=m.BASE,m.BACKUPS
        m.BASE,m.BACKUPS=self.base,self.backups
        self.addCleanup(setattr,m,'BASE',oldbase)
        self.addCleanup(setattr,m,'BACKUPS',oldbackups)
        handoff=(ROOT/'src/auto_xy_ratos_handoff_rc16_postprint_sdreset_rc16.py').read_bytes()
        self.assertIn(m.git_blob(handoff),m.HANDOFF_BLOBS)
        (self.base/'klipper/auto_xy_ratos_handoff_rc16.py').write_bytes(handoff)
        self.old,self.new={},{}
        originals={
            ADDON:'src/auto_xy_postprint_inline_footer_rc16.py',
            WORKER:'src/tools/rc16_postprint_inline_rc16.py',
        }
        for src,dst,oldblob,newblob in m.SOURCES:
            original=(ROOT/originals[dst]).read_bytes()
            replacement=(ROOT/src).read_bytes()
            self.assertEqual(m.git_blob(original),oldblob)
            self.assertEqual(m.git_blob(replacement),newblob)
            self.old[dst]=original
            self.new[dst]=replacement
            (self.base/dst).write_bytes(original)
        self.owner=root/'saved_xy_offsets'
        self.owner.write_bytes(b'PRIVATE XY - DO NOT EDIT')
        self.cfg=root/'printer.cfg'
        self.cfg.write_bytes(b'[heater_bed]\n#*# control = pid\n#*# z_offset = private\n')
        self.patches=[
            patch.object(m,'runtime',
                side_effect=lambda expect_inline=True,expect_footer_fix=True,
                    expect_start_lifecycle=False:{
                  'status':'POST_START_LIFECYCLE_IDLE_PROTECTED'
                      if expect_start_lifecycle else
                      'SIGNED_TERMINAL_RUNTIME_IDLE_PROTECTED'}),
            patch.object(m,'_systemd_props',return_value={
                'MainPID':'101','InvocationID':'a'*32,
                'ActiveState':'active','SubState':'running'}),
            patch.object(m,'_restart',
                side_effect=lambda old,expect_inline=True,expect_footer_fix=True,
                    expect_start_lifecycle=False:{
                  'status':'POST_START_LIFECYCLE_IDLE_PROTECTED'
                      if expect_start_lifecycle else
                      'SIGNED_TERMINAL_RUNTIME_IDLE_PROTECTED'}),
            patch.object(m,'_new_candidates',return_value=self.new),
            patch.object(m,'_tty_sudo',return_value=None),
        ]
        for pa in self.patches:
            pa.start()
            self.addCleanup(pa.stop)

    def test_readonly_gate_recognizes_exact_current_two_sources(self):
        self.assertEqual(m.check()['status'],
                         'READY_FOR_SUPERVISED_MOTION_LIFECYCLE_FIX')
        self.assertEqual(list(self.backups.iterdir()),[])
        for dest in self.old:
            self.assertEqual((self.base/dest).read_bytes(),self.old[dest])

    def test_installer_updates_only_two_sources_and_restores_both(self):
        got=m.install()
        self.assertEqual(got['status'],'NEW_RUNTIME_VERIFIED')
        self.assertEqual(got['source_state'],
                         'POST_START_LIFECYCLE_SOURCES_VERIFIED')
        self.assertFalse(got['physical_printer_tested'])
        for dest in self.new:
            self.assertEqual((self.base/dest).read_bytes(),self.new[dest])
        self.assertEqual(m.check()['status'],
                         'MOTION_LIFECYCLE_ALREADY_PRESENT')
        receipt=Path(got['receipt'])
        self.assertEqual(receipt.stat().st_mode&0o777,0o600)
        self.assertEqual(receipt.parent.stat().st_mode&0o777,0o700)
        meta=json.loads(receipt.read_text())
        self.assertEqual(meta['schema'],'rc16-postprint-inline-motion-v1')
        self.assertEqual(len(meta['files']),2)
        restored=m.rollback(str(receipt))
        self.assertEqual(restored['status'],'ORIGINAL_RUNTIME_VERIFIED')
        for dest in self.old:
            self.assertEqual((self.base/dest).read_bytes(),self.old[dest])
        self.assertEqual(self.owner.read_bytes(),b'PRIVATE XY - DO NOT EDIT')
        self.assertIn(b'control = pid',self.cfg.read_bytes())

    def test_restart_failure_restores_original_source_set(self):
        calls=[]
        def once(old,expect_inline=True,expect_footer_fix=True,
                 expect_start_lifecycle=False):
            calls.append(expect_start_lifecycle)
            if len(calls)==1:
                raise m.Refuse('NEW_KLIPPER_SERVICE_NOT_RELOADED')
            return {'status':'SIGNED_TERMINAL_RUNTIME_IDLE_PROTECTED'}
        with patch.object(m,'_restart',side_effect=once):
            with self.assertRaisesRegex(
                m.Refuse,'INSTALL_FAILED_ORIGINAL_RUNTIME_VERIFIED'):
                m.install()
        self.assertEqual(calls,[True,False])
        for dest in self.old:
            self.assertEqual((self.base/dest).read_bytes(),self.old[dest])

    def test_owner_edits_and_bad_private_backups_refused(self):
        (self.base/WORKER).write_bytes(b'#owner override')
        with self.assertRaisesRegex(m.Refuse,'UNKNOWN_OWNER_EDITED_INSTALLED_SOURCE'):
            m.check()
        self.assertEqual(list(self.backups.iterdir()),[])
        (self.base/WORKER).write_bytes(self.old[WORKER])
        receipt=Path(m.install()['receipt'])
        (receipt.parent/'original_1.py').write_bytes(b'#damaged')
        with self.assertRaisesRegex(m.Refuse,'PRIVATE_BACKUP_CORRUPTED'):
            m.rollback(str(receipt))

    def test_sources_python39_and_installer_does_not_edit_factory(self):
        self.assertTrue(ast.parse(SCRIPT.read_text(),feature_version=(3,9)).body)
        self.assertEqual(set(self.old),{ADDON,WORKER})
        self.assertNotIn('printer.cfg',repr(m.SOURCES))
        self.assertNotIn('auto_xy_gate.py',repr(m.SOURCES))
        self.assertNotIn('auto_xy_ratos_handoff_rc16.py',repr(m.SOURCES))

class LoadedStatus(unittest.TestCase):
    def test_real_loaded_guard_marker_and_idle_restrictions(self):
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
            'virtual_sdcard':{'is_active':False,'file_path':'old.gcode'},
            'gcode_macro _VAOC':{'is_started':False},
            'auto_xy_ratos_handoff_rc16':{
                'enabled':True,'armed':True,'busy':False,
                'sd_api_guarded':True,'resume_api_guarded':True},
            'save_variables':{'variables':{
                'auto_xy_v2_fault':0,'auto_xy_v2_in_progress':0}},
        }
        post={
            'enabled':True,'hook_installed':True,
            'ready_phase':'INLINE_COMMAND_ARMED',
            'inline_command_registered':True,
            'replaces_end_print':False,'replaces_finish_gate':False,
            'cancel_entry_guard_healthy':True,'next_print_armed':False,
            'active_postprint_session':False,
            'owner_mechanical_clearance_ack':False,
            'terminal_position_proof':'SIGNED_INLINE_ANCHOR_V2',
            'printing_start_marker':'AUTHENTICATED_PRINTING_BEGAN_V1',
            'printing_began':False,
        }
        def lookup(url):
            if url=='/printer/info':return {'state':'ready'}
            if url.endswith('?auto_xy_postprint_rc16'):
                return {'status':{'auto_xy_postprint_rc16':post}}
            return {'status':status}
        with patch.object(m,'_http',side_effect=lookup):
            self.assertEqual(m.runtime(expect_start_lifecycle=True)['status'],
                             'POST_START_LIFECYCLE_IDLE_PROTECTED')
            post.pop('printing_start_marker')
            with self.assertRaisesRegex(
                m.Refuse,'NEW_AUTHENTICATED_PRINT_START_LIFECYCLE_NOT_LOADED'):
                m.runtime(expect_start_lifecycle=True)
            status['print_stats']['state']='printing'
            with self.assertRaisesRegex(m.Refuse,'ACTIVE_OR_UNKNOWN_PRINT_STATS'):
                m.runtime(expect_start_lifecycle=False)

    def test_restart_requires_password_prompt_and_new_systemd_generation(self):
        calls=[]
        def run(cmd,**kw):
            calls.append((cmd,kw))
            return CompletedProcess(cmd,0,b'',b'')
        new={'MainPID':'200','InvocationID':'b'*32,
             'ActiveState':'active','SubState':'running'}
        with patch.object(m.shutil,'which',side_effect=lambda x:'/usr/bin/'+x),\
             patch.object(m.subprocess,'run',side_effect=run),\
             patch.object(m,'_systemd_props',side_effect=[new,new]),\
             patch.object(m,'runtime',return_value={
                'status':'POST_START_LIFECYCLE_IDLE_PROTECTED'}),\
             patch.object(m.time,'sleep',return_value=None):
            m._restart({'MainPID':'100','InvocationID':'a'*32},
                       expect_start_lifecycle=True)
        self.assertEqual(calls[0][0],
           ['/usr/bin/sudo','/usr/bin/systemctl','restart','klipper'])
        self.assertIsNone(calls[0][1]['stdin'])
        self.assertNotIn('-n',calls[0][0])

if __name__=='__main__':
    unittest.main()
