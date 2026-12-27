"""Synthetic systemd unit generation acceptance, no sudo or printer calls."""
import ast
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
import auto_xy_postprint_service_generation_rc16 as g

FIRST='a'*32
SECOND='b'*32


def unit(pid=100,inv=FIRST,active='active',sub='running'):
    return {'MainPID':str(pid),'InvocationID':inv,
            'ActiveState':active,'SubState':sub}


class RestartGenerationTest(unittest.TestCase):
    def test_py39(self):
        file=ROOT/'src/auto_xy_postprint_service_generation_rc16.py'
        self.assertTrue(ast.parse(file.read_text(),feature_version=(3,9)).body)

    def test_new_invocation_proof_even_on_same_main_pid(self):
        old=g.baseline(unit(100,FIRST))
        self.assertTrue(g.new_generation(old,unit(100,SECOND)))
        self.assertTrue(g.stable_new_generation(
            old,unit(100,SECOND),unit(100,SECOND)))

    def test_old_still_running_is_never_proof(self):
        old=g.baseline(unit())
        self.assertFalse(g.new_generation(old,unit()))
        self.assertFalse(g.stable_new_generation(old,unit(),unit()))

    def test_pid_only_fallback_requires_change(self):
        old=g.baseline(unit(inv=''))
        self.assertFalse(g.new_generation(old,unit(100,inv='')))
        self.assertTrue(g.new_generation(old,unit(101,inv='')))

    def test_same_invocation_with_changed_pid_refuses(self):
        old=g.baseline(unit(100,FIRST))
        self.assertFalse(g.new_generation(old,unit(101,FIRST)))

    def test_two_polls_must_have_same_new_generation(self):
        old=g.baseline(unit(100,FIRST))
        self.assertFalse(g.stable_new_generation(
            old,unit(101,SECOND),unit(102,SECOND)))
        self.assertFalse(g.stable_new_generation(
            old,unit(101,SECOND),unit(101,FIRST)))

    def test_shutdown_and_starting_do_not_authorize(self):
        old=g.baseline(unit())
        for props in (unit(101,SECOND,'inactive','dead'),
                      unit(101,SECOND,'activating','start'),
                      unit(0,SECOND)):
            with self.subTest(props=props):
                self.assertFalse(g.new_generation(old,props))

    def test_stopped_old_service_can_only_be_baseline_in_recovery(self):
        stopped=unit(pid=0,inv='',active='inactive',sub='dead')
        with self.assertRaises(g.GenerationRefused):
            g.baseline(stopped)
        original=g.baseline(stopped,allow_stopped=True)
        self.assertTrue(g.new_generation(original,unit(300,SECOND)))
        self.assertTrue(g.stable_new_generation(
            original,unit(300,SECOND),unit(300,SECOND)))
        with self.assertRaises(g.GenerationRefused):
            g.baseline(unit(pid=400,inv=FIRST,active='failed',
                            sub='failed'),allow_stopped=True)

    def test_missing_mainpid_or_unknown_base_refuses(self):
        with self.assertRaises(g.GenerationRefused):
            g.baseline({'ActiveState':'active'})
        with self.assertRaises(g.GenerationRefused):
            g.baseline(unit(pid=0))
        with self.assertRaises(g.GenerationRefused):
            g.baseline(unit(active='failed'))

    def test_never_return_a_raw_service_message(self):
        with self.assertRaisesRegex(
                g.GenerationRefused,'KLIPPER_RESTART_MAINPID_UNKNOWN'):
            g.baseline({'MainPID':'password/private/path',
                        'ActiveState':'active'})

    def test_restart_error_codes_are_fixed_and_not_raw_stderr(self):
        self.assertEqual(g.restart_class(returncode=1),
                         'KLIPPER_RESTART_NONZERO_EXIT_1')
        self.assertEqual(g.restart_class(returncode=-9),
                         'KLIPPER_RESTART_SUBPROCESS_FAILURE')
        self.assertEqual(g.restart_class(OSError('private password')),
                         'KLIPPER_RESTART_OSERROR')
        from subprocess import TimeoutExpired
        self.assertEqual(g.restart_class(TimeoutExpired('private',45)),
                         'KLIPPER_RESTART_TIMEOUT')
        self.assertNotIn('private',g.restart_class(OSError('private')))


if __name__=='__main__':unittest.main()
