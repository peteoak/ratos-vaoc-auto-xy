"""Real repository byte verification for exactly pinned postprint candidate.

No download or printer writes. This executes the actual Git blob digest
gate using source files present in the authoritative repository checkout.
"""
import ast
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
import auto_xy_postprint_pinned_sources_rc16 as pins
import auto_xy_postprint_file_adapter_rc16 as files


class PinnedCandidateAcceptance(unittest.TestCase):
    def test_python39_grammar(self):
        file=ROOT/'src/auto_xy_postprint_pinned_sources_rc16.py'
        self.assertTrue(ast.parse(file.read_text(),feature_version=(3,9)).body)

    def sample(self):
        return {path:(ROOT/path).read_bytes() for path in pins.SOURCES}

    def test_actual_10_repository_source_files_match_immutable_git_blob_sha(self):
        raw=self.sample()
        source,sha=pins.validate_snapshot(raw)
        self.assertEqual(set(source),files.PAYLOAD)
        self.assertEqual(set(sha),files.PAYLOAD)
        self.assertEqual(len(source),10)
        for target,data in source.items():
            self.assertEqual(files.sha(data),sha[target])

    def test_source_urls_are_immutable_and_not_current_development_branch(self):
        urls=pins.immutable_source_urls()
        self.assertEqual(set(urls),set(pins.SOURCES))
        for p,url in urls.items():
            self.assertIn('/'+pins.SOURCE_REV+'/',url)
            self.assertTrue(url.endswith('/'+p))
            self.assertNotIn('/main/',url)

    def test_single_modified_source_byte_refuses_everything(self):
        raw=self.sample()
        k='src/auto_xy_postprint_rc16.py'
        raw[k]=raw[k]+b'\n'
        with self.assertRaisesRegex(pins.SourcePinRefused,
                                    'PINNED_SOURCE_BLOB_MISMATCH'):
            pins.validate_snapshot(raw)

    def test_extra_or_missing_file_refuses(self):
        raw=self.sample()
        raw['src/unknown.py']=b'danger'
        with self.assertRaisesRegex(pins.SourcePinRefused,
                                    'UNREVIEWED_SOURCE_PATH_SET'):
            pins.validate_snapshot(raw)
        raw.pop('src/unknown.py')
        raw.pop('config/auto_xy_postprint_rc16.cfg')
        with self.assertRaisesRegex(pins.SourcePinRefused,
                                    'UNREVIEWED_SOURCE_PATH_SET'):
            pins.validate_snapshot(raw)

    def test_arbitrary_shas_cannot_be_supplied_from_callers(self):
        raw=self.sample()
        path='src/tools/rc16_prepare_worker_postprint.py'
        raw[path]=b'evil'
        with self.assertRaises(pins.SourcePinRefused):
            pins.validate_snapshot(raw)

    def test_immutable_release_sha_not_mutable_branch(self):
        self.assertEqual(len(pins.SOURCE_REV),40)
        self.assertTrue(all(c in '0123456789abcdef'
                            for c in pins.SOURCE_REV))
        self.assertEqual(pins.SOURCE_REV,
                         'd6dad9f5858a8aa5e8b09a95ffbf5079a670621b')


if __name__=='__main__':
    unittest.main()
