"""Syntactic Python 3.9 compatibility acceptance for the actual user's RatOS Pi."""
import ast
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]
SOURCE=(
    'src/auto_xy_postprint_rc16.py',
    'src/auto_xy_postprint_rc16_supervised.py',
    'src/auto_xy_postprint_end_origin_rc16_lab.py',
    'src/auto_xy_postprint_cancel_interceptor_rc16_lab.py',
    'src/auto_xy_postprint_measure_rc16_lab.py',
    'src/auto_xy_postprint_supervised_rc16_lab.py',
    'src/auto_xy_ratos_handoff_rc16_postprint.py',
    'src/tools/rc16_prepare_worker_postprint.py',
    'src/tools/rc16_postprint_terminal_lab.py',
    'scripts/rc16_postprint_supervised_install.py',
)


class RatOSPython39Compatibility(unittest.TestCase):
    def test_each_supervised_runtime_parses_with_python39_grammar(self):
        for path in SOURCE:
            with self.subTest(path=path):
                source=(ROOT/path).read_text(encoding='utf-8')
                tree=ast.parse(source,filename=path,feature_version=(3,9))
                self.assertTrue(tree.body)

    def test_no_explicit_python310_union_type_annotations(self):
        for path in SOURCE:
            with self.subTest(path=path):
                tree=ast.parse((ROOT/path).read_text(encoding='utf-8'),
                               feature_version=(3,9))
                for node in ast.walk(tree):
                    if isinstance(node,ast.AnnAssign) and isinstance(
                            node.annotation,ast.BinOp) and isinstance(
                                node.annotation.op,ast.BitOr):
                        self.fail(path+' has non-Python3.9 union annotation')

    def test_no_expected_branch_without_runtime_addon_installed(self):
        # Source-only tests must not mutate the installed printer or enable
        # automatic post-print calibration by merely importing.
        root=(ROOT/'config/auto_xy_postprint_rc16.cfg').read_text()
        self.assertIn('AUTOXY_POSTPRINT_NEXT_ON ACK=1',root)
        self.assertNotIn('SAVE_VARIABLE',root)
        self.assertIn('AUTO_XY_POSTPRINT_NEXT_OFF',root)


if __name__=='__main__':
    unittest.main()
