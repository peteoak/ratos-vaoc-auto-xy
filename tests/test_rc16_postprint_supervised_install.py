"""Offline, tempdir-only transaction tests for RC16 postprint beta installer."""
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

REPO=Path(__file__).resolve().parents[1]
path=REPO/'scripts/rc16_postprint_supervised_install.py'
spec=importlib.util.spec_from_file_location('supervised_beta_install',path)
installer=importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class InstallTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root=Path(self.temp.name)
        self.r={'auto_xy':root/'auto_xy','config':root/'printer_data/config',
                'extras':root/'klipper/klippy/extras',
                'backups':root/'AutoXY_Postprint_RC16_Backups'}
        for key in ('auto_xy','config','extras'):
            self.r[key].mkdir(parents=True)
        for part in ('klipper','workers','vision'):
            (self.r['auto_xy']/part).mkdir()
        original_repo={
            'klipper/auto_xy_gate.py':'src/auto_xy_gate_rc16.py',
            'klipper/auto_xy_ratos_handoff_rc16.py':'src/auto_xy_ratos_handoff_rc16.py',
            'workers/rc16_prepare_worker.py':'src/tools/rc16_prepare_worker.py',
            'vision/auto_xy_vision_worker.py':'src/auto_xy_vision_worker_rc16.py',
            'vision/auto_xy_detector_rc16.py':'src/auto_xy_detector_rc16.py',
        }
        for dst,source in original_repo.items():
            raw=(REPO/source).read_bytes()
            self.assertEqual(installer.sha(raw),installer.ORIGINALS[dst],
                             'source mismatch in canonical repo: '+dst)
            target=installer.target(self.r,dst)
            target.write_bytes(raw)
        self.cfg=self.r['config']/'printer.cfg'
        self.cfg.write_bytes(b'# Private printer.cfg\n[include RatOS.cfg]\n')
        self.sources={dst:(REPO/source).read_bytes()
                      for source,(dst,digest) in installer.PAYLOADS.items()}
        for path,(dst,blob) in installer.PAYLOADS.items():
            self.assertEqual(installer.git_blob(self.sources[dst]),blob)
        self.original={dst:installer.target(self.r,dst).read_bytes()
                       for dst in installer.ORIGINALS}
        self.original_cfg=self.cfg.read_bytes()
        self.idle_patch=patch.object(installer,'assert_idle_printer',return_value=True)
        self.idle_patch.start()
        self.addCleanup(self.idle_patch.stop)

    def install(self,restart=False):
        return installer.install(
            self.r,ack=True,sources=self.sources,restart=restart)

    def test_tempdir_full_install_then_restore_without_touching_other_files(self):
        user=self.r['auto_xy']/'vision'/'private_camera_commission.json'
        user.write_bytes(b'PRIVATE CAMERA DETAILS')
        result=self.install()
        self.assertEqual(result['status'],'INSTALLED_SUPERVISED_BETA_DEFAULT_OFF')
        receipt=Path(result['receipt'])
        self.assertTrue(receipt.is_file())
        self.assertTrue((self.r['extras']/'auto_xy_postprint_rc16.py').is_symlink())
        self.assertEqual(self.cfg.read_bytes(),self.original_cfg+installer.INCLUDE)
        for rel,data in self.sources.items():
            self.assertEqual(installer.target(self.r,rel).read_bytes(),data)
        self.assertEqual(user.read_bytes(),b'PRIVATE CAMERA DETAILS')
        r=installer.rollback(self.r,receipt,restart=False)
        self.assertEqual(r['status'],'ROLLED_BACK_TO_EXACT_PRIOR_SOURCES')
        self.assertEqual(self.cfg.read_bytes(),self.original_cfg)
        for rel,data in self.original.items():
            self.assertEqual(installer.target(self.r,rel).read_bytes(),data)
        for name in self.sources:
            if name not in self.original:
                self.assertFalse(installer.target(self.r,name).exists())
        self.assertFalse((self.r['extras']/'auto_xy_postprint_rc16.py').exists())
        self.assertEqual(user.read_bytes(),b'PRIVATE CAMERA DETAILS')

    def test_deprecated_on_printer_cli_refuses_before_any_changes(self):
        # The historical beta failed on a real RatOS; an updated source
        # blob must not silently make its old install CLI usable again.
        import contextlib
        import io
        with patch.object(installer,'roots',return_value=self.r),\
                contextlib.redirect_stderr(io.StringIO()):
            rc=installer.main(['install','--ack-supervised'])
        self.assertEqual(rc,2)
        self.assertEqual(self.cfg.read_bytes(),self.original_cfg)
        self.assertFalse(self.r['backups'].exists())

    def test_original_unknown_source_refuses_before_any_modification(self):
        gate=self.r['auto_xy']/'klipper/auto_xy_gate.py'
        gate.write_bytes(b'local unsafe modifications')
        with self.assertRaisesRegex(installer.Refuse,'differs'):
            self.install()
        self.assertEqual(self.cfg.read_bytes(),self.original_cfg)
        self.assertFalse(self.r['backups'].exists())

    def test_existing_plugin_and_symlink_refuse(self):
        addon=self.r['auto_xy']/'klipper/auto_xy_postprint_rc16.py'
        addon.write_bytes(b'existing plugin content')
        with self.assertRaisesRegex(installer.Refuse,'Unrecognised existing'):
            self.install()
        self.assertEqual(addon.read_bytes(),b'existing plugin content')
        self.assertFalse(self.r['backups'].exists())

    def test_source_blob_mismatch_refuses_before_backup(self):
        self.sources['klipper/auto_xy_postprint_rc16.py']=b'corrupted'
        with self.assertRaisesRegex(installer.Refuse,'digest failed'):
            self.install()
        self.assertFalse(self.r['backups'].exists())

    def test_rollback_refuses_mutated_klipper_extension(self):
        result=self.install()
        plugin=self.r['auto_xy']/'klipper/auto_xy_postprint_rc16.py'
        plugin.write_bytes(b'changed by someone else')
        with self.assertRaisesRegex(installer.Refuse,'changed since backup'):
            installer.rollback(self.r,Path(result['receipt']),restart=False)
        self.assertEqual(plugin.read_bytes(),b'changed by someone else')

    def test_automatic_rollback_when_first_restart_fails(self):
        calls=[0]
        def restart():
            calls[0]+=1
            if calls[0]==1:raise installer.Refuse('restart failed')
        with patch.object(installer,'_restart_klipper',side_effect=restart):
            with self.assertRaisesRegex(installer.Refuse,'original files restored'):
                self.install(restart=True)
        self.assertEqual(calls[0],2)
        self.assertEqual(self.cfg.read_bytes(),self.original_cfg)
        for rel,raw in self.original.items():
            self.assertEqual(installer.target(self.r,rel).read_bytes(),raw)
        self.assertFalse((self.r['extras']/'auto_xy_postprint_rc16.py').exists())

    def test_old_installer_can_report_rollback_failure_when_disk_restore_succeeds(self):
        # Fault-injection reproduces the exact type-only error from the
        # owner's Pi without proving it was caused by sudo/systemctl.
        # Critically: the last rollback step may fail at service restart
        # even when all file restores have already succeeded.
        calls=[0]
        def fail_restart():
            calls[0]+=1
            raise installer.Refuse('Klipper service restart failed; applying rollback')
        with patch.object(installer,'_restart_klipper',side_effect=fail_restart):
            with self.assertRaisesRegex(
                    installer.Refuse,
                    'INSTALL FAILED and automatic rollback needs manual review'):
                self.install(restart=True)
        self.assertEqual(calls[0],2)
        self.assertEqual(self.cfg.read_bytes(),self.original_cfg)
        for rel,raw in self.original.items():
            self.assertEqual(installer.target(self.r,rel).read_bytes(),raw)
        for rel in self.sources:
            if rel not in self.original:
                self.assertFalse(installer.target(self.r,rel).exists())
        self.assertFalse((self.r['extras']/'auto_xy_postprint_rc16.py').exists())
        self.assertTrue(self.r['backups'].exists())

    def test_empty_backup_folder_fails_on_symlink_root(self):
        r=self.r
        secret=Path(self.temp.name)/'external'
        secret.mkdir()
        r['backups'].symlink_to(secret,target_is_directory=True)
        with self.assertRaisesRegex(installer.Refuse,'linked'):
            self.install()
        self.assertEqual(list(secret.iterdir()),[])

    def test_no_print_start_when_acknowledgement_missing(self):
        with self.assertRaisesRegex(installer.Refuse,'explicitly acknowledge'):
            installer.install(self.r,ack=False,sources=self.sources,restart=False)
        self.assertFalse(self.r['backups'].exists())

    def test_read_only_site_check_does_not_create_any_file(self):
        self.assertEqual(installer.local_preflight(self.r),self.original_cfg)
        self.assertFalse(self.r['backups'].exists())
        self.assertEqual(self.cfg.read_bytes(),self.original_cfg)

    def test_payload_targets_are_only_known_trusted_folders(self):
        self.assertEqual(len(installer.PAYLOADS),10)
        for source,(dest,blob) in installer.PAYLOADS.items():
            self.assertNotIn('..',dest)
            self.assertEqual(len(blob),40)
            self.assertIn(installer.target(self.r,dest).parent,(
                self.r['config'],
                self.r['auto_xy']/'klipper',
                self.r['auto_xy']/'workers',
            ))


if __name__=='__main__':
    unittest.main()
