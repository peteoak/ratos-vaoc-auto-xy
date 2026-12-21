"""RC16 offline repeated physical-home hypothesis comparison, NOT a printer guard."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from auto_xy_bootstrap_repeat_homing_rc16 import (
    EvidenceRefused, compare_two_rehomed_manifests,
)

LABELS=('zero_before','x_negative','y_negative','zero_return')
POSES=((0,0),(-.25,0),(0,-.25),(0,0))


def manifest(session,homing,temps=None):
    return dict(
        schema=1,tool=0,
        commissioned_center_px=[960.,546.],
        commissioned_radius_px=151.,
        session_id=session,homing_epoch=homing,camera_id='camera_fixed_0001',
        temperatures_c=temps or {'bed':90.,'t0':155.,'t1':155.},
        frames=[dict(label=label, image=label+'.jpg',
                     pose_mm=list(pos),tool=0,
                     session_id=session,homing_epoch=homing,
                     captured_at_ms=1000+index*950)
                for index,(label,pos) in enumerate(zip(LABELS,POSES))])


def fake_replay(prefix,centre=(1100.,540.),x=(-75.,0.),y=(0.,-75.),
                status='PROVISIONAL_UNTRUSTED_POSES',authorised=False):
    return dict(tool=0,motion_correspondence=status,
                printer_print_authorized=authorised,
                saved_offsets_modified=False,commissioning_modified=False,
                provisional_match={
                    'action':'SUPERVISED_REVIEW_ONLY_DO_NOT_PRINT',
                    'reference_center_px':list(centre),
                    'x_displacement_px':list(x),
                    'y_displacement_px':list(y)},
                images={label:{
                    'camera_frame_shape':[1000,1200,3],
                    'image_sha256':prefix+str(index).zfill(2)}
                    for index,label in enumerate(LABELS)})


class RepeatedHomeReplay(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.a=Path(self.tmp.name)/'home_a.json'
        self.b=Path(self.tmp.name)/'home_b.json'
        self.meta_a=manifest('session_a_0001','homing_a_0001')
        self.meta_b=manifest('session_b_0002','homing_b_0002',
                             temps={'bed':91.,'t0':156.,'t1':153.})
        self.dump()
        self.evidence_a=fake_replay('homeA_')
        self.evidence_b=fake_replay('homeB_',centre=(1103.,542.),
                                    x=(-75.4,.4),y=(.5,-75.5))

    def dump(self):
        self.a.write_text(json.dumps(self.meta_a))
        self.b.write_text(json.dumps(self.meta_b))

    def assess(self):
        def replay(path):
            return self.evidence_a if path==self.a else self.evidence_b
        return compare_two_rehomed_manifests(self.a,self.b,replay=replay)

    def test_stable_repeated_home_is_advisory_only(self):
        a=self.a.read_bytes();b=self.b.read_bytes()
        result=self.assess()
        self.assertEqual(result['status'],
                         'PROVISIONAL_REPEATABLE_IMAGE_SHIFT_NEEDS_REAL_HOMING_EVIDENCE')
        self.assertFalse(result['printer_print_authorized'])
        self.assertTrue(result['operator_declared_epochs_are_not_hardware_proof'])
        self.assertFalse(result['saved_offsets_modified'])
        self.assertFalse(result['commissioning_modified'])
        self.assertEqual(self.a.read_bytes(),a)
        self.assertEqual(self.b.read_bytes(),b)

    def test_homing_shift_is_detected_as_unstable(self):
        self.evidence_b['provisional_match']['reference_center_px']=[1125.,560.]
        with self.assertRaisesRegex(EvidenceRefused,
                                    'NOT repeatable'):
            self.assess()

    def test_motion_scale_changes_between_homes_refused(self):
        self.evidence_b['provisional_match']['y_displacement_px']=[0.,-100.]
        with self.assertRaisesRegex(EvidenceRefused,
                                    'motion vectors NOT repeatable'):
            self.assess()

    def test_distinct_rehome_epochs_mandatory(self):
        self.meta_b['homing_epoch']=self.meta_a['homing_epoch']
        for row in self.meta_b['frames']:
            row['homing_epoch']=self.meta_b['homing_epoch']
        self.dump()
        with self.assertRaisesRegex(EvidenceRefused,
                                    'homing_epoch'):
            self.assess()

    def test_cold_hot_mismatch_is_not_homing_repeatability(self):
        self.meta_b['temperatures_c']['bed']=115.
        self.dump()
        with self.assertRaisesRegex(EvidenceRefused,
                                    'Temperature plateau changed'):
            self.assess()

    def test_absent_thermal_evidence_is_refused(self):
        self.meta_a.pop('temperatures_c')
        self.dump()
        with self.assertRaisesRegex(EvidenceRefused,
                                    'complete declared thermal evidence'):
            self.assess()

    def test_same_image_bytes_across_homes_refuse(self):
        self.evidence_b['images']['zero_before']['image_sha256']=(
            self.evidence_a['images']['x_negative']['image_sha256'])
        with self.assertRaisesRegex(EvidenceRefused,
                                    'eight distinct'):
            self.assess()

    def test_uncertain_frame_set_cannot_be_repeatable(self):
        self.evidence_b['motion_correspondence']='REFUSED'
        with self.assertRaisesRegex(EvidenceRefused,
                                    'BOTH homes'):
            self.assess()

    def test_changed_tool_or_commissioning_refused(self):
        self.meta_b['tool']=1
        for row in self.meta_b['frames']:
            row['tool']=1
        self.dump()
        with self.assertRaisesRegex(EvidenceRefused,
                                    'profile or tool'):
            self.assess()
        self.meta_b['tool']=0
        for row in self.meta_b['frames']:
            row['tool']=0
        self.meta_b['commissioned_center_px']=[1000,500]
        self.dump()
        with self.assertRaisesRegex(EvidenceRefused,
                                    'profile or tool'):
            self.assess()

    def test_pre_authorised_frame_is_refused(self):
        self.evidence_b['printer_print_authorized']=True
        with self.assertRaisesRegex(EvidenceRefused,
                                    'Unexpected replay authorization'):
            self.assess()

    def test_camera_swap_refused(self):
        self.meta_b['camera_id']='another_camera_0001'
        self.dump()
        with self.assertRaisesRegex(EvidenceRefused,
                                    'camera declaration'):
            self.assess()


if __name__=='__main__':
    unittest.main()
