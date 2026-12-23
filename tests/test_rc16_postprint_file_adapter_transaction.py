"""Source-only actual-filesystem RC16 installer transaction acceptance.

No printer hardware, Klipper daemon or network. Creates all source trees
inside a disposable tempfile directory. The *real* PR45 transaction runner
calls the *real* restricted file adapter callbacks, with separately faked
service restart and protected handoff readiness. Tests never authorize motion.
"""
from pathlib import Path
import ast
import importlib.util
import json
import os
import stat
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
def load(name,path):
    spec=importlib.util.spec_from_file_location(name,ROOT/path)
    obj=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(obj)
    return obj

fs=load('postprint_fs_v2','src/auto_xy_postprint_file_adapter_rc16.py')
tx=load('postprint_tx','src/auto_xy_postprint_install_transaction_rc16.py')

SOURCE_BY_TARGET={
 'klipper/auto_xy_ratos_handoff_rc16.py':
  'src/auto_xy_ratos_handoff_rc16_postprint.py',
 'workers/rc16_prepare_worker.py':
  'src/tools/rc16_prepare_worker_postprint.py',
 'workers/rc16_postprint_terminal_lab.py':
  'src/tools/rc16_postprint_terminal_lab.py',
 'klipper/auto_xy_postprint_rc16.py':
  'src/auto_xy_postprint_rc16.py',
 'klipper/auto_xy_postprint_rc16_supervised.py':
  'src/auto_xy_postprint_rc16_supervised.py',
 'klipper/auto_xy_postprint_end_origin_rc16_lab.py':
  'src/auto_xy_postprint_end_origin_rc16_lab.py',
 'klipper/auto_xy_postprint_cancel_interceptor_rc16_lab.py':
  'src/auto_xy_postprint_cancel_interceptor_rc16_lab.py',
 'klipper/auto_xy_postprint_measure_rc16_lab.py':
  'src/auto_xy_postprint_measure_rc16_lab.py',
 'klipper/auto_xy_postprint_supervised_rc16_lab.py':
  'src/auto_xy_postprint_supervised_rc16_lab.py',
 'config/auto_xy_postprint_rc16.cfg':
  'config/auto_xy_postprint_rc16.cfg',
}
ORIGINAL_SOURCE={
 'klipper/auto_xy_gate.py':'src/auto_xy_gate_rc16.py',
 'klipper/auto_xy_ratos_handoff_rc16.py':'src/auto_xy_ratos_handoff_rc16.py',
 'workers/rc16_prepare_worker.py':'src/tools/rc16_prepare_worker.py',
 'vision/auto_xy_vision_worker.py':'src/auto_xy_vision_worker_rc16.py',
 'vision/auto_xy_detector_rc16.py':'src/auto_xy_detector_rc16.py',
}


class ActualFileAdapterTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        parent=Path(self.tmp.name)
        self.roots={
          'auto_xy':parent/'auto_xy',
          'config':parent/'printer_data/config',
          'extras':parent/'klipper/klippy/extras',
          'backups':parent/'private_backups',
        }
        for key in ('auto_xy','config','extras'):
            self.roots[key].mkdir(parents=True)
        for part in ('klipper','workers','vision'):
            (self.roots['auto_xy']/part).mkdir()
        for alias,relative in ORIGINAL_SOURCE.items():
            raw=(ROOT/relative).read_bytes()
            self.assertEqual(fs.sha(raw),fs.ORIGINALS[alias])
            destination=self.dest(alias)
            destination.write_bytes(raw)
        self.cfg=self.roots['config']/'printer.cfg'
        self.original_cfg=b'# PRIVATE CONFIG OWNER\n[include RatOS.cfg]\n'
        self.cfg.write_bytes(self.original_cfg)
        os.chmod(self.cfg,0o640)
        self.owner_secret=self.roots['config']/'private_saved_offsets.cfg'
        self.owner_secret.write_bytes(b'PRIVATE XY OFFSETS DO NOT TOUCH')
        sources={name:(ROOT/relative).read_bytes()
                 for name,relative in SOURCE_BY_TARGET.items()}
        self.adapter=fs.SourceTransaction(
            self.roots,sources,{n:fs.sha(v) for n,v in sources.items()})

    def dest(self,alias):
        if alias.startswith('config/'):
            return self.roots['config']/alias.split('/',1)[1]
        return self.roots['auto_xy']/alias

    def real_run(self,fail_restarts=(),fail_new=False,fail_old=False,
                 fail_apply=False):
        calls=[]
        phase=[]
        rt={'name':'old'}
        def preflight():calls.append('preflight');self.adapter.preflight()
        def backup():calls.append('backup');self.adapter.backup_originals()
        def apply():
            calls.append('apply')
            if fail_apply:
                # Model a torn write: one payload has been replaced,
                # but the rest of the transaction is still original.
                target='workers/rc16_prepare_worker.py'
                fs.atomic(self.dest(target),self.adapter.payload[target])
                raise RuntimeError('PRIVATE_APPLY_ERROR')
            self.adapter.apply_new_sources()
        def restart():
            index=len([x for x in calls if x.startswith('restart')])+1
            calls.append('restart_%d'%index)
            if index in fail_restarts:raise RuntimeError('PRIVATE_RESTART_ERROR')
            # A first restart may happen AFTER a partial-apply failure
            # and already-restored sources, so ordinal is NOT evidence
            # of which configuration Klipper would load. Determine the
            # synthetic runtime from the actual tempdir source state.
            rt['name']='new' if self.adapter.link().is_symlink() else 'old'
        def verify_new():
            calls.append('verify_new')
            if fail_new:raise RuntimeError('NEW_PLUGIN_START_FAILED_PRIVATE')
            self.adapter.verify_new_sources()
            self.assertEqual(rt['name'],'new')
        def verify_old():
            calls.append('verify_old')
            if fail_old:raise RuntimeError('ORIGINAL_RUNTIME_PRIVATE_ERROR')
            self.assertEqual(rt['name'],'old')
        def receipt(name,item):
            phase.append(name)
            self.adapter.durable_receipt(name,item)
        def invoke():
            return tx.orchestrate(
                prove_idle_and_restart_capability=preflight,
                backup_originals=backup,
                apply_new_sources=apply,
                restart_klipper=restart,
                verify_new_runtime=verify_new,
                restore_sources=self.adapter.restore_sources,
                verify_original_sources=self.adapter.verify_original_sources,
                verify_original_runtime=verify_old,
                durable_receipt=receipt)
        return invoke,calls,phase

    def test_python39_source(self):
        self.assertTrue(ast.parse((ROOT/'src/auto_xy_postprint_file_adapter_rc16.py').read_text(),
                                  feature_version=(3,9)).body)

    def test_exact_destination_allowlist_cannot_write_arbitrary_other_files(self):
        with self.assertRaisesRegex(fs.Refused,'UNREVIEWED_PAYLOAD'):
            fs.SourceTransaction(self.roots,
                {'etc/passwd':b'wrong'},{'etc/passwd':fs.sha(b'wrong')})
        self.assertFalse(self.roots['backups'].exists())

    def test_readonly_preflight_and_source_pins(self):
        result=self.adapter.preflight()
        self.assertEqual(result['count'],5)
        self.assertFalse(self.roots['backups'].exists())
        self.assertFalse(self.adapter.link().exists())
        self.assertEqual(self.cfg.read_bytes(),self.original_cfg)

    def test_no_source_changed_without_full_private_backup(self):
        self.adapter.preflight()
        self.adapter.backup_originals()
        d=self.adapter.backup
        self.assertEqual(stat.S_IMODE(d.stat().st_mode),0o700)
        idx=json.loads((d/'source_receipt.json').read_text())
        self.assertEqual(len(idx['entries']),11)
        for item in idx['entries'].values():
            if item['existed']:
                backup=d/item['backup']
                self.assertEqual(stat.S_IMODE(backup.stat().st_mode),0o600)
                self.assertEqual(fs.sha(backup.read_bytes()),item['before'])
        self.assertEqual(self.cfg.read_bytes(),self.original_cfg)
        self.assertEqual(self.owner_secret.read_bytes(),
                         b'PRIVATE XY OFFSETS DO NOT TOUCH')

    def test_apply_verified_and_restore_preserves_exact_printer_cfg_mode(self):
        self.adapter.preflight()
        self.adapter.backup_originals()
        self.adapter.apply_new_sources()
        self.assertTrue(self.adapter.link().is_symlink())
        self.assertTrue(self.cfg.read_bytes().endswith(fs.INCLUDE))
        self.assertEqual(stat.S_IMODE(self.cfg.stat().st_mode),0o640)
        self.assertTrue(self.adapter.verify_new_sources() is None)
        self.adapter.restore_sources()
        self.assertEqual(self.cfg.read_bytes(),self.original_cfg)
        self.assertEqual(stat.S_IMODE(self.cfg.stat().st_mode),0o640)
        self.assertFalse(self.adapter.link().exists())
        self.assertEqual(self.owner_secret.read_bytes(),
                         b'PRIVATE XY OFFSETS DO NOT TOUCH')

    def test_writes_nothing_when_existing_gate_hash_does_not_match(self):
        self.dest('klipper/auto_xy_gate.py').write_bytes(b'owner code changed')
        with self.assertRaisesRegex(fs.Refused,'ORIGINAL_SOURCE_HASH'):
            self.adapter.preflight()
        self.assertFalse(self.roots['backups'].exists())

    def test_unknown_postprint_file_refuses_before_backup(self):
        found=self.dest('klipper/auto_xy_postprint_rc16.py')
        found.write_text('local version')
        with self.assertRaisesRegex(fs.Refused,'UNKNOWN_POSTPRINT_FILE'):
            self.adapter.preflight()
        self.assertEqual(found.read_text(),'local version')
        self.assertFalse(self.roots['backups'].exists())

    def test_post_backup_owner_edit_blocks_apply(self):
        self.adapter.preflight()
        self.adapter.backup_originals()
        self.cfg.write_bytes(b'owner changed printer.cfg')
        with self.assertRaisesRegex(fs.Refused,'SOURCE_CHANGED_AFTER_BACKUP'):
            self.adapter.apply_new_sources()
        self.assertEqual(self.cfg.read_bytes(),b'owner changed printer.cfg')
        self.assertFalse(self.adapter.link().is_symlink())

    def test_partial_source_failure_automatically_restores_original_sha(self):
        invoke,calls,phases=self.real_run(fail_apply=True)
        with self.assertRaises(tx.TransactionRefused) as cm:invoke()
        self.assertEqual(cm.exception.result['phase'],
                         'ORIGINAL_RUNTIME_VERIFIED')
        self.assertIn('ORIGINAL_SOURCES_RESTORED',phases)
        self.assertEqual(self.adapter.verify_original_sources()['source_state'],
                         'ORIGINAL_HASHES_VERIFIED')
        self.assertEqual(self.cfg.read_bytes(),self.original_cfg)
        self.assertEqual(self.owner_secret.read_bytes(),
                         b'PRIVATE XY OFFSETS DO NOT TOUCH')

    def test_service_restart_twice_failed_keeps_source_receipt_truth(self):
        invoke,calls,phases=self.real_run(fail_restarts=(1,2))
        with self.assertRaises(tx.TransactionRefused) as cm:invoke()
        self.assertEqual(cm.exception.result['phase'],
                         'ORIGINAL_RUNTIME_NOT_VERIFIED')
        self.assertEqual(cm.exception.result['source_state'],
                         'ORIGINAL_HASHES_VERIFIED')
        self.assertEqual(self.adapter.verify_original_sources()['source_state'],
                         'ORIGINAL_HASHES_VERIFIED')
        d=json.loads((self.adapter.backup/'phase_receipt.json').read_text())
        recorded=[x['phase'] for x in d['phases']]
        self.assertIn('ORIGINAL_SOURCES_RESTORED',recorded)
        self.assertLess(recorded.index('ORIGINAL_SOURCES_RESTORED'),
                        recorded.index('ORIGINAL_RUNTIME_NOT_VERIFIED'))
        self.assertNotIn('PRIVATE_RESTART_ERROR',json.dumps(d))
        self.assertEqual(self.cfg.read_bytes(),self.original_cfg)

    def test_failed_new_runtime_forces_exact_rollback_and_second_restart(self):
        invoke,calls,phases=self.real_run(fail_new=True)
        with self.assertRaises(tx.TransactionRefused) as cm:invoke()
        self.assertEqual(cm.exception.result['phase'],'ORIGINAL_RUNTIME_VERIFIED')
        self.assertEqual(calls.count('restart_1'),1)
        self.assertEqual(calls.count('restart_2'),1)
        self.adapter.verify_original_sources()
        self.assertFalse(self.adapter.link().exists())

    def test_unknown_change_before_rollback_refuses_without_touching_owner(self):
        self.adapter.preflight()
        self.adapter.backup_originals()
        self.adapter.apply_new_sources()
        unknown=self.dest('klipper/auto_xy_postprint_rc16.py')
        unknown.write_bytes(b'OWNER CHANGED FILE')
        cfg_after=self.cfg.read_bytes()
        with self.assertRaisesRegex(fs.Refused,'OWNER_EDIT_OR_UNKNOWN_FILE'):
            self.adapter.restore_sources()
        self.assertEqual(unknown.read_bytes(),b'OWNER CHANGED FILE')
        self.assertEqual(self.cfg.read_bytes(),cfg_after)
        self.assertTrue(self.adapter.link().is_symlink())

    def test_unknown_dangling_extension_symlink_blocks_every_restore_write(self):
        self.adapter.preflight()
        self.adapter.backup_originals()
        self.adapter.apply_new_sources()
        link=self.adapter.link()
        link.unlink()
        link.symlink_to('/NON_EXISTENT_UNRELATED_OWNER_DESTINATION')
        before_cfg=self.cfg.read_bytes()
        with self.assertRaisesRegex(fs.Refused,'UNKNOWN_LINK_REFUSE_ROLLBACK'):
            self.adapter.restore_sources()
        self.assertTrue(link.is_symlink())
        self.assertEqual(os.readlink(link),
                         '/NON_EXISTENT_UNRELATED_OWNER_DESTINATION')
        self.assertEqual(self.cfg.read_bytes(),before_cfg)

    def test_exact_original_file_permissions_restored_after_content_recovered(self):
        self.adapter.preflight()
        self.adapter.backup_originals()
        self.adapter.apply_new_sources()
        worker=self.dest('workers/rc16_prepare_worker.py')
        original=self.adapter.before['workers/rc16_prepare_worker.py'][0]
        original_mode=self.adapter.before['workers/rc16_prepare_worker.py'][1]
        fs.atomic(worker,original,0o600)
        self.assertEqual(stat.S_IMODE(worker.stat().st_mode),0o600)
        self.adapter.restore_sources()
        self.assertEqual(worker.read_bytes(),original)
        self.assertEqual(stat.S_IMODE(worker.stat().st_mode),original_mode)
        self.adapter.verify_original_sources()

    def test_symlinked_config_refused_before_any_backup(self):
        self.cfg.unlink()
        other=self.roots['config']/'private.cfg'
        other.write_bytes(self.original_cfg)
        self.cfg.symlink_to(other)
        with self.assertRaises(fs.Refused):
            self.adapter.preflight()
        self.assertEqual(other.read_bytes(),self.original_cfg)

    def test_unknown_extension_symlink_refused_even_when_target_missing(self):
        extra=self.adapter.link()
        extra.symlink_to('/invalid/target')
        with self.assertRaisesRegex(fs.Refused,'UNKNOWN_KLIPPER_ADDON_LINK'):
            self.adapter.preflight()

    def test_private_phase_receipt_no_offets_or_secrets(self):
        invoke,calls,phases=self.real_run(fail_restarts=(1,2))
        with self.assertRaises(tx.TransactionRefused):invoke()
        raw=(self.adapter.backup/'phase_receipt.json').read_text()
        self.assertNotIn('PRIVATE_RESTART_ERROR',raw)
        self.assertNotIn('PRIVATE XY OFFSETS',raw)
        self.assertFalse(json.loads(raw)['phases'][-1]['printer_print_authorized'])


if __name__=='__main__':
    unittest.main()
