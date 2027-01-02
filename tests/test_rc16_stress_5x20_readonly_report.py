"""Read-only stress report analysis, six checkpoints and common shared Y."""
import importlib.util
from pathlib import Path
import tempfile
import json
import unittest

ROOT=Path(__file__).resolve().parents[1]
SPEC=importlib.util.spec_from_file_location(
    'stress_report_analyzer',ROOT/'scripts/rc16_stress_5x20_readonly_report.py')
s=importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(s)

def example():
    init=[-.02601,.01123]
    original=[-.127329409629779,-.24902894095742162,.0225]
    rows=[]
    for i in range(6):
        delta=[-.00583*i,-.00147*i]
        pos=[.00190*i,.0088*i]
        t1=[init[0]+delta[0]+pos[0],init[1]+delta[1]+pos[1]]
        rows.append({
            'index':i,'status':'OBSERVED_NO_OFFSET_CHANGE',
            'initial_t1_minus_t0_mm':init,
            'relative_t1_minus_t0_mm':[init[k]+delta[k] for k in (0,1)],
            'relative_change_from_start_mm':delta,
            't0_position_from_initial_t0_mm':pos,
            't1_position_from_initial_t0_mm':t1,
            'temperature_samples':[{
                'actual_c':[125.,125.],
                'chamber_actual_c':26.+i*.2} for _ in range(3)],
            'elapsed_from_initial_camera_s':296.*i,
        })
    return {
        'status':'COMPLETE','mode':'IDLE_SIMULATED_PRINT',
        'stored_offsets_writes_authorized':False,
        'print_authorized':False,
        'original_saved_offsets':original,
        'original_offsets_still_equal':True,
        'cycles':[{'cycle':i,'toolchanges':20,
                   'T0_lines':95,'T1_lines':95} for i in range(1,6)],
        'checkpoints':rows,
    }

class ReportAnalysis(unittest.TestCase):
    def test_six_checked_t0t1_original_and_relative_deltas(self):
        data=s.summarize(example())
        self.assertEqual(data['status'],'COMPLETE')
        self.assertEqual(data['toolchanges_recorded'],100)
        self.assertEqual(data['checkpoints_validated'],6)
        self.assertTrue(data['single_shared_Y_gantry'])
        self.assertFalse(data['XY_nozzle_offsets_ever_corrected'])
        self.assertEqual(data['table'][0]['checkpoint'],0)
        self.assertEqual(data['table'][-1]['toolchanges_total'],100)
        self.assertAlmostEqual(data['table'][-1]['T1_minus_T0_mm'][0],
                               -.05516,places=5)
        self.assertFalse(data['table'][-1]['within_XY_0p030mm'])
        self.assertIn('ONE Y gantry',data['interpretation'])

    def test_untrusted_or_inconsistent_report_fails_closed(self):
        data=example()
        data['checkpoints'][3]['relative_change_from_start_mm']=[.02,0]
        with self.assertRaisesRegex(ValueError,'Inconsistent'):
            s.summarize(data)
        data=example()
        data['stored_offsets_writes_authorized']=True
        with self.assertRaisesRegex(ValueError,'Not the authenticated'):
            s.summarize(data)
        data=example()
        data['cycles'][2]['toolchanges']=19
        with self.assertRaisesRegex(ValueError,'Incomplete or invalid'):
            s.summarize(data)

    def test_readonly_file_and_latest_selection(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            private=root/'20270102-123000_simstress'
            private.mkdir()
            path=private/'simulation.json'
            data=example()
            path.write_text(json.dumps(data))
            self.assertEqual(s.latest(root),path)
            self.assertEqual(s.read_report(path),data)
            self.assertEqual(s.summarize(s.read_report(path))['checkpoints_validated'],6)
            path.unlink()
            path.symlink_to(root/'other.json')
            with self.assertRaisesRegex(ValueError,'untrusted'):
                s.read_report(path)

if __name__=='__main__':unittest.main()
