"""Offline tests for bounded, read-only recent-camera diagnostic collection."""
import importlib.util
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]/'scripts'
spec = importlib.util.spec_from_file_location('recent_cameras', ROOT/'rc16_collect_recent_camera_runs.py')
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


class RecentCameraCollectorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)/'runs'
        self.root.mkdir()
        self.out = Path(self.tmp.name)/'out'
        self.out.mkdir()

    def make_run(self, name, data, image=b'fake image', extras=None):
        folder = self.root/name
        folder.mkdir()
        (folder/'report.json').write_text(json.dumps(data))
        (folder/'001_t0_preflight_attempt_1.jpg').write_bytes(image)
        for n, payload in (extras or {}).items():
            (folder/n).write_bytes(payload)
        return folder

    def test_zip_keeps_original_and_both_raw_and_annotated(self):
        folder = self.make_run('20261219-101010_print',
                               {'status':'FAILED_DO_NOT_PRINT','capture_failures':[{'label':'t0'}]},
                               extras={'detected_001_t0_preflight_attempt_1.jpg':b'overlay'})
        report_before = (folder/'report.json').read_bytes()
        pic_before = (folder/'001_t0_preflight_attempt_1.jpg').read_bytes()
        archive = tool.create(self.root,self.out,count=5,log=None)
        with zipfile.ZipFile(archive) as z:
            files=set(z.namelist())
            self.assertIn('runs/20261219-101010_print/report.json',files)
            self.assertIn('runs/20261219-101010_print/001_t0_preflight_attempt_1.jpg',files)
            self.assertIn('runs/20261219-101010_print/detected_001_t0_preflight_attempt_1.jpg',files)
            self.assertEqual(json.loads(z.read('run_index.json'))[0]['capture_failures'],1)
        self.assertEqual((folder/'report.json').read_bytes(),report_before)
        self.assertEqual((folder/'001_t0_preflight_attempt_1.jpg').read_bytes(),pic_before)

    def test_refuse_symlinked_run_and_exclude_symlinked_image(self):
        run=self.make_run('20261218-101010_print',{'status':'CALIBRATED_AND_VAOC_EXITED'})
        (self.root/'linked').symlink_to(run,target_is_directory=True)
        (run/'linked.jpg').symlink_to(run/'001_t0_preflight_attempt_1.jpg')
        chosen=tool.recent_runs(self.root,10)
        self.assertEqual(chosen,[run])
        archive=tool.create(self.root,self.out,count=10,log=None)
        with zipfile.ZipFile(archive) as z:
            self.assertNotIn('runs/20261218-101010_print/linked.jpg',z.namelist())

    def test_refuse_size_budget_without_writing(self):
        self.make_run('20261218-101010_print',{'status':'FAILED_DO_NOT_PRINT'},
                      image=b'x'*(tool.MAX_FILE_BYTES+1))
        with self.assertRaisesRegex(tool.Refuse,'Oversized file'):
            tool.create(self.root,self.out,log=None)
        self.assertEqual(list(self.out.iterdir()),[])

    def test_refuse_missing_reports(self):
        with self.assertRaisesRegex(tool.Refuse,'No report'):
            tool.create(self.root,self.out,log=None)

    def test_recent_log_excerpt_bounded(self):
        log=self.out/'klippy.log'
        log.write_text('nothing\ncamera HTTP 503\nother line\nAutoXY failed detection\n')
        excerpt=tool.read_log_tail(log)
        self.assertIn(b'camera HTTP 503',excerpt)
        self.assertIn(b'AutoXY failed detection',excerpt)
        self.assertNotIn(b'other line',excerpt)

    def test_index_reports_zero_images_when_retained(self):
        folder=self.make_run('20261218-101010_print',{'status':'FAILED_DO_NOT_PRINT'})
        (folder/'001_t0_preflight_attempt_1.jpg').unlink()
        archive=tool.create(self.root,self.out,log=None)
        with zipfile.ZipFile(archive) as z:
            self.assertEqual(json.loads(z.read('run_index.json'))[0]['image_count'],0)


if __name__=='__main__':
    unittest.main()
