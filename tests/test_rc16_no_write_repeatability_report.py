"""No-write X carriage and shared Y gantry camera repeatability report summary.

Strict schema and source/evidence corroboration. No printer, files or
temperatures modified in these synthetic offline tests.
"""
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

ROOT=Path(__file__).resolve().parents[1]
SPEC=importlib.util.spec_from_file_location(
    'rc16_repeatability_reader',ROOT/'scripts/rc16_analyze_no_write_repeatability.py')
a=importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(a)

def report(n=21):
    samples=[]
    for i in range(n):
        tool=i%2
        x=.0015*i*(1 if tool==0 else -1)
        y=.01+.001*i
        images={}
        for tag,noise in (('A',0.),('B',.001)):
            images[tag]={
                'center_px':[640.+x*300.,480.+y*300.],
                'from_tool_baseline_mm':[x+noise,y+noise],
                'path':'private_photo_'+str(i)+'_'+tag+'.jpg',
                'sha256':'a'*64}
        samples.append({
            'tool':tool,'visit_index':i,'change_count':i,
            'images':images,'b_minus_a_mm':[.001,.001],
            'relative_change_mm':[-.003*i,.001] if tool else None,
            'repeatability_thermal':{
                'actual_c':[124.7+i*.02,125.1+i*.02],
                'target_c':[125.,125.]},
            'chamber_air':{'sensor':'temperature_sensor chamber_temp',
                           'actual_c':25.8+i*.03}})
    offsets=[-.127329409629779,-.249028940957,0.0225]
    return {
        'status':'ENDURANCE_COMPLETE_AND_VAOC_EXITED',
        'mode':'IDLE','operation_mode':'ENDURANCE_NO_WRITE_REPEATABILITY',
        'original_offsets':offsets,
        'final_offsets':list(offsets),
        'endurance_calibration_offsets':list(offsets),
        'corrections_applied':0,
        'endurance':{
            'status':'COMPLETED','no_offset_correction':True,
            'start_offsets':list(offsets),
            'thermal_stability_band_c':2.,
            'initial_thermal_reference':{
                'actual_c':[124.7,125.1],'target_c':[125.,125.]}},
        'endurance_visits':samples}

class ReadOnlyAnalyzer(unittest.TestCase):
    def test_twenty_tool_changes_and_shared_y_not_independent_axes(self):
        output=a.summarize(report())
        self.assertTrue(output['complete'])
        self.assertEqual(output['toolchanges_recorded'],20)
        self.assertEqual(output['saved_offset_corrections_applied_during_test'],0)
        self.assertTrue(output['temperatures_within_reference_band'])
        self.assertEqual(output['T0_nozzle_actual_range_c'],[124.7,125.1])
        self.assertEqual(output['T1_nozzle_actual_range_c'],[125.1,125.5])
        self.assertIn('ONE physical Y gantry',output['shared_y_interpretation'])
        self.assertIsNotNone(output['T1_minus_T0_change_span_mm'])

    def test_changed_offset_or_correction_rejected(self):
        for key in ('original_offsets','final_offsets',
                    'endurance_calibration_offsets'):
            sample=report()
            sample[key][0]+=.011
            with self.subTest(key=key),self.assertRaisesRegex(
                    ValueError,'saved offset mismatch'):
                a.summarize(sample)
        sample=report()
        sample['corrections_applied']=1
        with self.assertRaisesRegex(ValueError,'saved offset mismatch'):
            a.summarize(sample)

    def test_fake_or_partial_report_refused(self):
        sample=report()
        sample['endurance']['no_offset_correction']=False
        with self.assertRaisesRegex(ValueError,'not an AutoXY'):
            a.summarize(sample)
        sample=report()
        sample['endurance_visits'][9]['tool']=0
        with self.assertRaisesRegex(ValueError,'reordered'):
            a.summarize(sample)

    def test_temperature_mismatch_makes_conclusions_unqualified(self):
        sample=report()
        sample['endurance_visits'][12]['repeatability_thermal']['actual_c'][0]=130.
        answer=a.summarize(sample)
        self.assertFalse(answer['temperatures_within_reference_band'])
        self.assertTrue(answer['complete'])

    def test_source_file_readonly_latest_selection(self):
        with TemporaryDirectory() as d:
            root=Path(d)
            folder=root/'20270102-130001_idle'
            folder.mkdir()
            source=folder/'report.json'
            original=report()
            source.write_text(json.dumps(original))
            self.assertEqual(a.find_latest(root),source)
            self.assertEqual(a.load(source),original)
            source.unlink()
            source.symlink_to(root/'fake.json')
            with self.assertRaisesRegex(ValueError,'not a symlink'):
                a.load(source)

if __name__=='__main__':unittest.main()
