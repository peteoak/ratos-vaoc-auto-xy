"""Offline replay regression for an UNTRUSTED four-frame initial nozzle shift.

Synthetic test JPEGs are not real nozzle photos. These tests establish robust
read-only file selection, candidate evidence and advisory-only control flow,
not printer-side homing accuracy, image classification or nozzle identity.
"""
import copy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import cv2
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from auto_xy_bootstrap_image_evidence_rc16 import (
    EvidenceRefused, _read_image, enumerate_untrusted_rims,
    load_manifest, replay_from_file,
)

LABELS=("zero_before","x_negative","y_negative","zero_return")
POSES=((0.,0.),(-.25,0.),(0.,-.25),(0.,0.))
CANDIDATES=((1100.,540.),(1025.,540.),(1100.,465.),(1102.,542.))


def candidate(x,y):
    return dict(center_px=[x,y],radius_px=151.,
                hough_rim=True,annular_corrob=True,normal_light=True)


class OfflineImageBootstrapTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.manifest={
            'schema':1,'commissioned_center_px':[960,546],
            'commissioned_radius_px':151,'tool':0,
            'session_id':'session_replay_00001',
            'homing_epoch':'homing_epoch_00001',
            'frames':[],
        }
        for index,(label,pose) in enumerate(zip(LABELS,POSES)):
            fn=label+'.jpg'
            image=np.full((240,320,3),100,dtype=np.uint8)
            cv2.rectangle(image,(15+index*4,15),(25+index*4,25),(180,180,180),-1)
            self.assertTrue(cv2.imwrite(str(self.root/fn),image))
            self.manifest['frames'].append({
                'label':label,'image':fn,'pose_mm':list(pose),
                'tool':0,'session_id':'session_replay_00001',
                'homing_epoch':'homing_epoch_00001',
                'captured_at_ms':1000+index*900,
            })
        self.write_manifest()

    def write_manifest(self):
        self.path=self.root/'replay.json'
        self.path.write_text(json.dumps(self.manifest),encoding='utf-8')

    def fake_extractor(self,frame,*,label,commissioned_center_px,
                       commissioned_radius_px):
        x,y=CANDIDATES[LABELS.index(label)]
        return [candidate(x,y)],{'synthetic':True}

    def test_four_fresh_images_produce_untrusted_motion_hypothesis(self):
        report=replay_from_file(self.path,extractor=self.fake_extractor)
        self.assertEqual(report['motion_correspondence'],
                         'PROVISIONAL_UNTRUSTED_POSES')
        self.assertGreater(
            report['provisional_match']['distance_from_commissioned_px'],96)
        self.assertFalse(report['printer_print_authorized'])
        self.assertFalse(report['saved_offsets_modified'])
        self.assertFalse(report['commissioning_modified'])
        self.assertIn('NOT been verified',report['important'])

    def test_replay_does_not_modify_images_or_manifest(self):
        originals={x.name:x.read_bytes() for x in self.root.iterdir()}
        replay_from_file(self.path,extractor=self.fake_extractor)
        self.assertEqual(originals,{x.name:x.read_bytes()
                                    for x in self.root.iterdir()})

    def test_replayed_duplicate_jpeg_bytes_refuse(self):
        (self.root/'x_negative.jpg').write_bytes(
            (self.root/'zero_before.jpg').read_bytes())
        with self.assertRaisesRegex(EvidenceRefused,
                                    'Identical camera bytes reused'):
            replay_from_file(self.path,extractor=self.fake_extractor)

    def test_different_session_or_homing_epoch_refuses(self):
        self.manifest['frames'][1]['homing_epoch']='different_epoch_001'
        self.write_manifest()
        with self.assertRaisesRegex(EvidenceRefused,
                                    'same tool/session/homing'):
            load_manifest(self.path)

    def test_different_tool_refuses(self):
        self.manifest['frames'][2]['tool']=1
        self.write_manifest()
        with self.assertRaises(EvidenceRefused):
            load_manifest(self.path)

    def test_wrong_pose_and_capture_time_refused(self):
        self.manifest['frames'][1]['pose_mm']=[-.1,0]
        self.write_manifest()
        with self.assertRaisesRegex(EvidenceRefused,
                                    'backlash waypoints'):
            load_manifest(self.path)
        self.manifest['frames'][1]['pose_mm']=[-.25,0]
        self.manifest['frames'][2]['captured_at_ms']=1000
        self.write_manifest()
        with self.assertRaisesRegex(EvidenceRefused,
                                    'stale or unordered'):
            load_manifest(self.path)

    def test_path_traversal_or_symlinked_image_refuses(self):
        self.manifest['frames'][0]['image']='../secret.jpg'
        self.write_manifest()
        with self.assertRaisesRegex(EvidenceRefused,'Unsafe image filename'):
            replay_from_file(self.path,extractor=self.fake_extractor)
        self.manifest['frames'][0]['image']='symlink.jpg'
        self.write_manifest()
        (self.root/'symlink.jpg').symlink_to(self.root/'zero_before.jpg')
        with self.assertRaisesRegex(EvidenceRefused,'linked'):
            replay_from_file(self.path,extractor=self.fake_extractor)

    def test_dark_image_refuses_without_best_guess(self):
        frame=np.zeros((640,640,3),dtype=np.uint8)
        with self.assertRaisesRegex(EvidenceRefused,'too dark'):
            enumerate_untrusted_rims(frame,label='zero_before',
                                     commissioned_center_px=[320,320],
                                     commissioned_radius_px=151)

    def test_annular_quality_is_independent_of_hough_circle(self):
        frame=np.full((640,640,3),100,dtype=np.uint8)
        found=np.asarray([[[350.,320.,151.]]],dtype=np.float32)
        with patch('auto_xy_bootstrap_image_evidence_rc16._coarse_nozzle_location',
                   return_value=(np.array([350.,320.]),.6)):
            with patch('auto_xy_bootstrap_image_evidence_rc16.cv2.HoughCircles',
                       return_value=found):
                with patch('auto_xy_bootstrap_image_evidence_rc16._local_annular_corrob',
                           return_value=False):
                    rows,stats=enumerate_untrusted_rims(
                        frame,label='zero_before',
                        commissioned_center_px=[320,320],
                        commissioned_radius_px=151)
                    self.assertEqual(rows,[])
                    self.assertEqual(stats['bounded_candidates'],1)
                with patch('auto_xy_bootstrap_image_evidence_rc16._local_annular_corrob',
                           return_value=True):
                    rows,stats=enumerate_untrusted_rims(
                        frame,label='zero_before',
                        commissioned_center_px=[320,320],
                        commissioned_radius_px=151)
                    self.assertEqual(len(rows),1)
                    self.assertTrue(rows[0]['annular_corrob'])
                    self.assertEqual(stats['independently_annular_supported'],1)

    def test_extra_ring_above_candidate_cap_refuses_not_truncates(self):
        frame=np.full((640,640,3),100,dtype=np.uint8)
        values=np.asarray([[200.,200.,151.]]*13,dtype=np.float32)
        with patch('auto_xy_bootstrap_image_evidence_rc16._coarse_nozzle_location',
                   return_value=(np.array([200.,200.]),.6)):
            with patch('auto_xy_bootstrap_image_evidence_rc16.cv2.HoughCircles',
                       return_value=values.reshape(1,13,3)):
                with self.assertRaisesRegex(EvidenceRefused,'Too many plausible'):
                    enumerate_untrusted_rims(
                        frame,label='zero_before',
                        commissioned_center_px=[200,200],
                        commissioned_radius_px=151)

    def test_no_circle_gives_no_provisional_nozzle(self):
        frame=np.full((640,640,3),100,dtype=np.uint8)
        with patch('auto_xy_bootstrap_image_evidence_rc16._coarse_nozzle_location',
                   return_value=(np.array([200.,200.]),.6)):
            with patch('auto_xy_bootstrap_image_evidence_rc16.cv2.HoughCircles',
                       return_value=None):
                rows,stats=enumerate_untrusted_rims(
                    frame,label='zero_before',
                    commissioned_center_px=[200,200],
                    commissioned_radius_px=151)
                self.assertEqual(rows,[])
                self.assertEqual(stats['hough_raw_candidates'],0)

    def test_real_opencv_hough_plus_annular_four_pose_synthetic_rims(self):
        """Actual OpenCV, not mocked detector. Still NOT real printer photos."""
        # Identical rim raster at both zero poses is expected; use a tiny
        # distant timestamp marker to keep all four JPEG payloads distinct
        # without injecting spurious Hough/radius quantisation noise.
        points=[(640,500),(565,500),(640,425),(640,500)]
        for index,label in enumerate(LABELS):
            frame=np.full((1000,1200,3),96,dtype=np.uint8)
            cv2.circle(frame,points[index],151,(10,10,10),7,cv2.LINE_AA)
            cv2.circle(frame,points[index],53,(25,25,25),3,cv2.LINE_AA)
            cv2.rectangle(frame,(30+index*10,30),(37+index*10,37),
                          (188,188,188),-1)
            self.assertTrue(cv2.imwrite(str(self.root/(label+'.jpg')),frame))
        self.manifest['commissioned_center_px']=[500.,500.]
        self.write_manifest()
        outcome=replay_from_file(self.path)
        self.assertEqual(outcome['motion_correspondence'],
                         'PROVISIONAL_UNTRUSTED_POSES',msg=str(outcome))
        self.assertGreater(
            outcome['provisional_match']['distance_from_commissioned_px'],96.)
        self.assertFalse(outcome['printer_print_authorized'])
        for label in LABELS:
            self.assertGreaterEqual(
                outcome['images'][label]['detector']['independently_annular_supported'],1)

    def test_no_candidate_in_motion_frame_refuses(self):
        def one_missing(frame,*,label,**kwargs):
            if label=='y_negative':
                return [],{'synthetic':True}
            return self.fake_extractor(frame,label=label,**kwargs)
        report=replay_from_file(self.path,extractor=one_missing)
        self.assertEqual(report['motion_correspondence'],'REFUSED')
        self.assertFalse(report['printer_print_authorized'])


if __name__=='__main__':
    unittest.main()
