"""New standalone AutoXY RC16 postprint v2 CLI: genuine temp files and fake services.

No printer, no sudo, no network and no nozzle movements. V2 bundles all
source-only helpers with Git blob integrity checks so private-receipt
rollback works even when GitHub becomes unavailable.
"""
import ast
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
sys.path.insert(0,str(ROOT/'tests'))
import test_rc16_postprint_file_adapter_transaction as fixture
import test_rc16_postprint_runtime_release_gate as runtime

INSTALLER=ROOT/'scripts/rc16_postprint_supervised_v2.py'
spec=importlib.util.spec_from_file_location('rc16_v2_installer',INSTALLER)
v2=importlib.util.module_from_spec(spec)
spec.loader.exec_module(v2)


class StandaloneV2Tests(unittest.TestCase):
    def setUp(self):
        self.fi=fixture.ActualFileAdapterTests('test_python39_source')
        self.fi.setUp()
        self.addCleanup(self.fi.doCleanups)
        self.oldroots=v2.ROOTS
        v2.ROOTS=self.fi.roots
        self.addCleanup(setattr,v2,'ROOTS',self.oldroots)
        self.libs=v2.install_bundled_libraries()
        self.pins=self.libs['auto_xy_postprint_pinned_sources_rc16']
        self.local={p:(ROOT/p).read_bytes() for p in self.pins.SOURCES}
        self.startups=0
        self.fail_startups=set()
        self.runtime_missing_guard=False
        def snapshot():
            on=(self.fi.roots['extras']/'auto_xy_postprint_rc16.py').is_symlink()
            state,info=runtime.healthy(postprint=on)
            if self.runtime_missing_guard and on:
                state['auto_xy_postprint_rc16']['cancel_entry_guard_healthy']=False
            return state,info
        self.snapshot=snapshot
        self.real_snapshot=v2._snapshot
        self.real_permission=v2._service_permission
        self.patchlist=[
            patch.object(v2,'_snapshot',side_effect=snapshot),
            patch.object(v2,'_fetch_candidate',return_value=self.local),
            patch.object(v2,'_service_permission',return_value=True),
            patch.object(v2,'_restart',side_effect=self.restart),
        ]
        for pt in self.patchlist:
            pt.start()
            self.addCleanup(pt.stop)

    def restart(self):
        self.startups+=1
        if self.startups in self.fail_startups:
            raise v2.InstallerRefused('FAKE_RESTART_REFUSED')

    def test_python39_cli_and_verified_five_embedded_helper_sources(self):
        self.assertTrue(ast.parse(INSTALLER.read_text(),feature_version=(3,9)).body)
        self.assertEqual(len(v2.BUNDLED_SOURCES),5)
        for name,source in v2.BUNDLED_SOURCES.items():
            self.assertEqual(v2.git_blob(source.encode('utf8')),
                             v2.BUNDLED_HASHES[name])
            # The released v2 file embeds an immutable reviewed PR49
            # snapshot, NOT an automatically-updated copy of current main.
            # Source-only fixes in later commits must never silently
            # mutate the previously downloaded, pinned printer installer.
            self.assertTrue(ast.parse(source,feature_version=(3,9)).body)
        self.assertEqual(
            v2.BUNDLED_SOURCE_COMMIT,
            '31b95e8f6fad69f2932275c8cf7d9d1c03f15eae')
        self.assertEqual(len(self.local),10)

    def test_no_maintenance_ack_refuses_without_source_change(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code=v2.main(['install'])
        self.assertEqual(code,2)
        self.assertIn('OWNER_MUST_CONFIRM_NO_NEW_PRINTS',out.getvalue())
        self.assertEqual(self.startups,0)
        self.assertFalse(self.fi.roots['backups'].exists())
        self.assertEqual(self.fi.cfg.read_bytes(),self.fi.original_cfg)

    def test_source_only_check_does_not_create_backups_or_restart(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code=v2.main(['check'])
        self.assertEqual(code,0)
        self.assertIn('READY_FOR_OPERATOR_SUPERVISED_INSTALL',out.getvalue())
        self.assertEqual(self.startups,0)
        self.assertFalse(self.fi.roots['backups'].exists())

    def test_full_new_install_v2_real_temporary_sources_and_active_runtime(self):
        result=v2._install()
        self.assertEqual(result['status'],'NEW_RUNTIME_VERIFIED')
        self.assertEqual(self.startups,1)
        self.assertFalse(result['postprint_next_print_armed'])
        self.assertTrue((self.fi.roots['extras']/'auto_xy_postprint_rc16.py').is_symlink())
        self.assertEqual(self.fi.owner_secret.read_bytes(),
                         b'PRIVATE XY OFFSETS DO NOT TOUCH')
        receipt=Path(result['receipt'])
        self.assertTrue(receipt.is_file())
        for index in range(10):
            self.assertTrue((receipt.parent/('candidate_%02d'%index)).is_file())
        text=receipt.read_text()
        self.assertNotIn('PRIVATE XY OFFSETS',text)
        self.assertIn('NEW_RUNTIME_VERIFIED',text)

    def test_recovery_is_offline_and_uses_private_verified_source_copies(self):
        result=v2._install()
        receipt=result['receipt']
        with patch.object(v2,'_fetch_candidate',side_effect=OSError('NO NETWORK')):
            report=v2._rollback(receipt,False)
        self.assertEqual(report['status'],'ORIGINAL_RUNTIME_VERIFIED')
        self.assertEqual(self.startups,2)
        self.assertFalse((self.fi.roots['extras']/'auto_xy_postprint_rc16.py').exists())
        self.assertEqual(self.fi.cfg.read_bytes(),self.fi.original_cfg)

    def test_corrupt_private_candidate_fails_before_any_restore(self):
        result=v2._install()
        receipt=Path(result['receipt'])
        (receipt.parent/'candidate_00').write_bytes(b'CHANGED')
        before=self.fi.cfg.read_bytes()
        with self.assertRaises(Exception):
            v2._rollback(str(receipt),False)
        self.assertEqual(self.startups,1)
        self.assertEqual(self.fi.cfg.read_bytes(),before)

    def test_failure_to_restart_new_klipper_proves_original_restored(self):
        self.fail_startups={1}
        with self.assertRaises(v2.InstallationFailure) as caught:
            v2._install()
        outcome=caught.exception.result
        self.assertEqual(outcome['phase'],'ORIGINAL_RUNTIME_VERIFIED')
        self.assertEqual(outcome['source_state'],'ORIGINAL_HASHES_VERIFIED')
        self.assertEqual(self.startups,2)
        self.assertEqual(self.fi.cfg.read_bytes(),self.fi.original_cfg)

    def test_postinstall_cancellation_failure_forces_original_rollback(self):
        self.runtime_missing_guard=True
        with self.assertRaises(v2.InstallationFailure) as caught:
            # No actual service interaction. The fake runtime is missing
            # the required native CANCEL_PRINT entry protection.
            with patch.object(v2,'READY_TIMEOUT',0.01),\
                 patch.object(v2.time,'sleep',return_value=None):
                v2._install()
        self.assertEqual(caught.exception.result['phase'],
                         'ORIGINAL_RUNTIME_VERIFIED')
        self.assertEqual(self.fi.cfg.read_bytes(),self.fi.original_cfg)

    def test_offline_ack_cannot_override_known_running_printer(self):
        installed=v2._install()
        def busy():
            snapshot,info=self.snapshot()
            snapshot['print_stats']['state']='printing'
            return snapshot,info
        with patch.object(v2,'_snapshot',side_effect=busy):
            with self.assertRaisesRegex(v2.InstallerRefused,
                                        'ACTIVE_PRINTER_NOT_IDLE_OR_PROTECTED'):
                v2._rollback(installed['receipt'],True)
        self.assertEqual(self.startups,1)
        self.assertTrue((self.fi.roots['extras']/'auto_xy_postprint_rc16.py').is_symlink())

    def test_explicit_ack_recovers_broken_but_idle_new_addon(self):
        installed=v2._install()
        self.runtime_missing_guard=True
        result=v2._rollback(installed['receipt'],True)
        self.assertEqual(result['status'],'ORIGINAL_RUNTIME_VERIFIED')
        self.assertEqual(self.startups,2)
        self.assertEqual(self.fi.cfg.read_bytes(),self.fi.original_cfg)

    def test_native_vaoc_active_refuses_broken_runtime_recovery_even_with_ack(self):
        installed=v2._install()
        self.runtime_missing_guard=True
        def running_vaoc():
            status,info=self.snapshot()
            status['gcode_macro _VAOC']['is_started']=True
            return status,info
        with patch.object(v2,'_snapshot',side_effect=running_vaoc):
            with self.assertRaisesRegex(
                    v2.InstallerRefused,'ACTIVE_PRINTER_NOT_IDLE_OR_PROTECTED'):
                v2._rollback(installed['receipt'],True)
        self.assertEqual(self.startups,1)

    def test_read_only_status_classifies_active_original_and_new_runtime(self):
        self.assertEqual(v2._readonly_status()['status'],
                         'ORIGINAL_RC16_IDLE_READY')
        v2._install()
        self.assertEqual(v2._readonly_status()['status'],
                         'POSTPRINT_RUNTIME_GUARDS_VERIFIED')

    def test_live_status_query_omits_unknown_addon_before_install(self):
        calls=[]
        def get(url,*args,**kw):
            calls.append(url)
            if '/printer/info' in url:
                return json.dumps({'result':{'state':'ready'}}).encode()
            if '?auto_xy_postprint_rc16' in url:
                raise AssertionError('unknown postprint must not be queried')
            return json.dumps({'result':{'status':self.snapshot()[0]}}).encode()
        with patch.object(v2,'_get',side_effect=get):
            found,_=self.real_snapshot()
        self.assertIn('auto_xy_ratos_handoff_rc16',found)
        self.assertEqual(len(calls),2)

    def test_unknown_moonraker_requires_extra_manual_recovery_ack(self):
        installed=v2._install()
        with patch.object(v2,'_snapshot',side_effect=OSError('not reachable')):
            with self.assertRaisesRegex(v2.InstallerRefused,
                                       'PRINTER_RUNTIME_UNAVAILABLE_OFFLINE_ACK_REQUIRED'):
                v2._rollback(installed['receipt'],False)
        self.assertEqual(self.startups,1)
        self.assertIn(b'[include auto_xy_postprint_rc16.cfg]',
                      self.fi.cfg.read_bytes())

    def test_postprint_loaded_snapshot_queries_optional_object(self):
        v2._install()
        urls=[]
        def get(url,*args,**kw):
            urls.append(url)
            if '/printer/info' in url:
                return json.dumps({'result':{'state':'ready'}}).encode()
            state,info=self.snapshot()
            if '?auto_xy_postprint_rc16' in url:
                return json.dumps({'result':{'status':{
                    'auto_xy_postprint_rc16':state['auto_xy_postprint_rc16']}}}).encode()
            # Existing base query must not fail on unknown addon.
            state=dict(state)
            state.pop('auto_xy_postprint_rc16',None)
            return json.dumps({'result':{'status':state}}).encode()
        with patch.object(v2,'_get',side_effect=get):
            state,info=self.real_snapshot()
        self.assertEqual(len(urls),3)
        self.assertEqual(state['auto_xy_postprint_rc16']['ready_phase'],
                         'HANDLERS_ARMED')

    def test_service_probe_never_executes_restart(self):
        import subprocess
        calls=[]
        def command(args,**kw):
            calls.append(args)
            self.assertEqual(args[1:3],['-n','-l'])
            return subprocess.CompletedProcess(args,0)
        with patch.object(v2.shutil,'which',side_effect=lambda n:'/usr/bin/'+n),\
             patch.object(v2.subprocess,'run',side_effect=command):
            self.assertTrue(self.real_permission())
        self.assertEqual(len(calls),1)
        self.assertIn('restart',calls[0])


if __name__=='__main__':unittest.main()
