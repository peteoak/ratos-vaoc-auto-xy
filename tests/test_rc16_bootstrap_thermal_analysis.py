"""Offline-only, privacy-preserving RC16 thermal vs homing camera-shift tests."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from auto_xy_bootstrap_thermal_analysis_rc16 import (
    EvidenceRefused, compare_thermal_plateaus
)


class CrossTemperatureOpticalAnalysis(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name)
        self.tool0=self.make_tool(0)
        self.tool1=self.make_tool(1)
        self.by_path={}
        for tool,files in ((0,self.tool0),(1,self.tool1)):
            for step,fp in files.items():
                stage='cold' if step.startswith('cold') else 'hot'
                offset=0 if step.endswith('a') else 1
                center=[960.,545.] if tool==0 else [955.,543.]
                if stage=='hot':
                    center=[center[0]+140.,center[1]+5.]
                center[0]+=offset*1.5
                self.by_path[str(fp.resolve())]=self.proof(
                    tool,stage,step,centre=center)

    def make_tool(self,tool):
        paths={}
        for step in ('cold_a','cold_b','hot_a','hot_b'):
            fp=self.root/('t%d_%s.json'%(tool,step))
            cold=step.startswith('cold')
            profile={'schema':1,'tool':tool,'commissioned_center_px':
                     [960.,546.] if tool==0 else [955.,543.],
                     'commissioned_radius_px':151,
                     'session_id':'session_t%d_%s'%(tool,step),
                     'homing_epoch':'homing_t%d_%s'%(tool,step),
                     'camera_id':'same_fixed_camera_01',
                     'temperatures_c':{'bed':25. if cold else 90.,
                                       't0':25. if cold else 155.,
                                       't1':25. if cold else 155.}}
            fp.write_text(json.dumps(profile),encoding='utf-8')
            paths[step]=fp
        return paths

    def proof(self,tool,stage,step,centre):
        return {
            'status':'PROVISIONAL_REPEATABLE_IMAGE_SHIFT_NEEDS_REAL_HOMING_EVIDENCE',
            'tool':tool,'camera_id':'same_fixed_camera_01',
            'mean_reference_center_px':centre,
            'mean_x_displacement_px':[-75.,0.],
            'mean_y_displacement_px':[0.,-75.],
            'printer_print_authorized':False,
            'saved_offsets_modified':False,
            'commissioning_modified':False,
            'image_sha256_list':['tool_%d_stage_%s_rehome_%s_img%d'%(tool,stage,step,i)
                                 for i in range(8)],
            'source_session_ids':['session_t%d_%s_one'%(tool,step),
                                  'session_t%d_%s_two'%(tool,step)],
            'declared_homing_epochs':['homing_t%d_%s_one'%(tool,step),
                                     'homing_t%d_%s_two'%(tool,step)],
        }

    def fake_compare(self,first,second):
        self.assertEqual(first.stem[:-1],second.stem[:-1])
        key=str(first.resolve())
        o=copy.deepcopy(self.by_path[key])
        other=self.by_path[str(second.resolve())]
        o['mean_reference_center_px']=[
            (a+b)/2 for a,b in zip(o['mean_reference_center_px'],
                                   other['mean_reference_center_px'])]
        # Each home contributes exactly four distinct frames in the real
        # comparer, so synthetic hashes are eight unique strings total.
        o['image_sha256_list']=o['image_sha256_list'][:4]+other['image_sha256_list'][:4]
        o['source_session_ids']=[o['source_session_ids'][0],
                                 other['source_session_ids'][0]]
        o['declared_homing_epochs']=[o['declared_homing_epochs'][0],
                                    other['declared_homing_epochs'][0]]
        return o

    def analyze(self,include_t1=True):
        return compare_thermal_plateaus(
            t0=self.tool0,t1=self.tool1 if include_t1 else None,
            compare=self.fake_compare)

    def test_large_repeatable_shift_is_not_automatically_thermal_cause(self):
        result=self.analyze()
        self.assertEqual(result['status'],
                         'OBSERVATIONAL_OFFLINE_TEMPERATURE_DISPLACEMENT_ONLY')
        self.assertTrue(result['tools']['t0']['shift_exceeds_original_96px_window'])
        self.assertEqual(result['relationship']['observed_shift_pattern'],
                         'SIMILAR_TWO_TOOL_IMAGE_SHIFT')
        self.assertEqual(result['causal_hardware_diagnosis'],'UNDETERMINED')
        self.assertFalse(result['printer_print_authorized'])
        self.assertFalse(result['initial_96px_commissioned_guard_changed'])
        self.assertFalse(result['saved_offsets_modified'])
        self.assertFalse(result['commissioning_modified'])

    def test_one_tool_still_cannot_claim_common_mode(self):
        result=self.analyze(include_t1=False)
        self.assertEqual(result['relationship']['observed_shift_pattern'],
                         'ONE_TOOL_ONLY_CAUSE_INDETERMINATE')
        self.assertFalse(result['printer_print_authorized'])

    def test_differential_shift_is_reported_not_diagnosed(self):
        for step in ('hot_a','hot_b'):
            self.by_path[str(self.tool1[step].resolve())][
                'mean_reference_center_px'][1]+=60.
        result=self.analyze()
        self.assertEqual(result['relationship']['observed_shift_pattern'],
                         'DIFFERENT_TWO_TOOL_IMAGE_SHIFT')
        self.assertGreater(result['relationship']['differential_shift_magnitude_px'],12.)
        self.assertEqual(result['causal_hardware_diagnosis'],'UNDETERMINED')

    def test_no_meaningful_temperature_change_refused(self):
        for step in ('hot_a','hot_b'):
            fp=self.tool0[step]
            row=json.loads(fp.read_text())
            row['temperatures_c']={'bed':29.,'t0':30.,'t1':30.}
            fp.write_text(json.dumps(row))
        with self.assertRaisesRegex(EvidenceRefused,
                                    'No meaningful declared temperature change'):
            self.analyze(include_t1=False)

    def test_false_claim_of_reusing_earlier_home_refused(self):
        first=str(self.tool0['cold_a'].resolve())
        hot=str(self.tool0['hot_a'].resolve())
        self.by_path[hot]['image_sha256_list'][0]=self.by_path[first][
            'image_sha256_list'][0]
        with self.assertRaisesRegex(EvidenceRefused,
                                    'Reused image evidence'):
            self.analyze(include_t1=False)

    def test_reused_homing_epoch_across_plateaus_refused(self):
        k=str(self.tool0['hot_a'].resolve())
        old=str(self.tool0['cold_a'].resolve())
        self.by_path[k]['declared_homing_epochs'][0]=(
            self.by_path[old]['declared_homing_epochs'][0])
        with self.assertRaisesRegex(EvidenceRefused,
                                    'Reused declared homing/session identity'):
            self.analyze(include_t1=False)

    def test_mismatched_camera_identity_refused(self):
        k=str(self.tool0['hot_a'].resolve())
        self.by_path[k]['camera_id']='other_camera_0001'
        with self.assertRaisesRegex(EvidenceRefused,
                                    'Camera identity changed'):
            self.analyze(include_t1=False)

    def test_cross_tool_mismatched_plateau_refused(self):
        for step in ('cold_a','cold_b'):
            fp=self.tool1[step]
            row=json.loads(fp.read_text())
            row['temperatures_c']['bed']=55.
            fp.write_text(json.dumps(row))
        with self.assertRaisesRegex(EvidenceRefused,
                                    'inconsistent thermal plateaus'):
            self.analyze()

    def test_reused_printer_source_path_across_tools_refused(self):
        self.tool1['cold_a']=self.tool0['cold_a']
        with self.assertRaisesRegex(EvidenceRefused,
                                    'Same replay manifest used'):
            self.analyze()

    def test_missing_fourth_rehome_refused(self):
        self.tool0.pop('hot_b')
        with self.assertRaisesRegex(EvidenceRefused,
                                    'Require exactly cold/hot'):
            self.analyze(include_t1=False)

    def test_bad_first_stage_proof_refused(self):
        self.by_path[str(self.tool0['cold_a'].resolve())][
            'printer_print_authorized']=True
        with self.assertRaisesRegex(EvidenceRefused,
                                    'Potentially unsafe previous proof'):
            self.analyze(include_t1=False)

    def test_changed_camera_motion_directions_are_diagnostic_alerts(self):
        for step in ('hot_a','hot_b'):
            self.by_path[str(self.tool0[step].resolve())][
                'mean_y_displacement_px']=[40.,-80.]
        result=self.analyze(include_t1=False)
        self.assertTrue(result['tools']['t0']['axis_scale_direction_changed'])
        self.assertFalse(result['printer_print_authorized'])


if __name__=='__main__':
    unittest.main()
