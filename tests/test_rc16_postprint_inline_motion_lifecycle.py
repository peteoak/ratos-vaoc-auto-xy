"""RC16 post-print authenticated print boundary; no printer actions.

The boundary marker runs after the sixth protected gate and RatOS native
startup, before model G-code. Real motor-off/rehome after camera proof is
never silently reclassified as safe; source reports which event occurred.
"""
import ast
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
sys.path.insert(0,str(ROOT/'src/tools'))
import rc16_postprint_inline_lifecycle_rc16 as sealer
import auto_xy_postprint_inline_motion_rc16 as addon
from test_rc16_postprint_terminal_lab import GCODE

NAME='__AutoXY_RC16_'+'e'*24+'.gcode'
class FakeGcmd:
    def __init__(self,token):self.token=token;self.msgs=[]
    def get(self,name,default=''):
        return self.token if name=='TOKEN' else default
    def respond_info(self,msg):self.msgs.append(str(msg))

class OneUseAuthenticatedBoundary(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/NAME
        self.path.write_bytes(GCODE+b'M73 P100\n')
        self.receipt=sealer.seal_postprint_terminal(
            Path(tmp.name),NAME,owner_armed=True)
        self.bytes=self.path.read_bytes()
        self.nonce=self.receipt['postprint_terminal_nonce']
        self.begin=b'AUTOXY_POSTPRINT_PRINTING_BEGAN TOKEN='+self.nonce.encode()
        self.end=b'AUTOXY_POSTPRINT_MEASURE TOKEN='+self.nonce.encode()
        self.begin_offset=self.bytes.index(self.begin)
        self.end_offset=self.bytes.index(self.end)
        self.stat=self.path.stat()
        self.ps={'phase':'FINISHING','filename':NAME,'invalid':False}
        self.sd={'file_path':str(self.path),'file_size':len(self.bytes),
                 'file_position':self.begin_offset+len(self.begin)+1,
                 'is_active':True}
        self.stats={'state':'printing','filename':NAME}
        self.obj=addon.AutoXYPostprintRC16.__new__(addon.AutoXYPostprintRC16)
        x=self.obj
        x.gate=SimpleNamespace(sts=lambda n:self.stats,
                     _protected_session=self.ps,flag=lambda n:False)
        x.printer=SimpleNamespace(lookup_object=lambda n:
                     SimpleNamespace(get_status=lambda t:self.sd))
        x.reactor=SimpleNamespace(monotonic=lambda:12.)
        x._cancelled=False
        x._owner_off=False
        x._done=False
        x._printing_began=False
        x._motion_invalid=False
        x._startup_event=None
        x._poststart_event=None
        x._prepared={'filename':NAME,'nonce':self.nonce,
              'fingerprint':[self.stat.st_dev,self.stat.st_ino,
               self.stat.st_size,self.stat.st_mtime_ns,self.stat.st_ctime_ns]}
        x._cancel=SimpleNamespace(healthy=lambda:True)

    def test_worker_inserts_two_signed_commands_in_correct_order(self):
        i=self.bytes.index(b'AUTOXY_PRINT_FINISH ')
        self.assertLess(i,self.begin_offset)
        self.assertLess(self.begin_offset,self.end_offset)
        self.assertIn(self.begin+b'\n',self.bytes)
        self.assertIn(self.end+b'\nEND_PRINT\n',self.bytes)
        self.assertTrue(self.bytes.endswith(b'M73 P100\n'))
        self.assertEqual(self.bytes.count(self.begin),1)
        self.assertEqual(self.bytes.count(self.end),1)
        self.assertNotIn(b'AUTOXY_POSTPRINT_SUCCESS_END',self.bytes)
        self.assertEqual(self.receipt['print_start_marker_command'],
                         'AUTOXY_POSTPRINT_PRINTING_BEGAN')

    def test_normal_preprint_homing_does_not_invalidate(self):
        self.ps['phase']='PREPARING'
        self.obj._on_motion_event('homing:home_rails_begin')
        self.obj._on_motion_event('stepper_enable:motor_off')
        self.assertFalse(self.obj._motion_invalid)
        self.obj.cmd_printing_began(FakeGcmd(self.nonce))
        self.assertTrue(self.obj._printing_began)
        self.assertFalse(self.obj._motion_invalid)

    def test_real_post_calibration_startup_event_is_reported_and_refused(self):
        self.obj._on_motion_event('stepper_enable:motor_off')
        self.assertTrue(self.obj._motion_invalid)
        self.assertEqual(self.obj._startup_event['event'],
                         'stepper_enable:motor_off')
        cmd=FakeGcmd(self.nonce)
        self.obj.cmd_printing_began(cmd)
        self.assertTrue(self.obj._printing_began)
        self.assertTrue(any('startup' in m for m in cmd.msgs))
        self.assertTrue(self.obj._motion_invalid)

    def test_real_poststart_homing_disables_optical_diagnostic(self):
        self.obj.cmd_printing_began(FakeGcmd(self.nonce))
        self.obj._on_motion_event('homing:home_rails_begin')
        self.assertEqual(self.obj._poststart_event['event'],
                         'homing:home_rails_begin')
        self.assertTrue(self.obj._motion_invalid)

    def test_second_marker_rejected_without_rearming(self):
        self.obj.cmd_printing_began(FakeGcmd(self.nonce))
        self.obj.cmd_printing_began(FakeGcmd(self.nonce))
        self.assertEqual(self.obj._poststart_event['event'],
                         'PRINT_START_MARKER_REFUSED')
        self.assertTrue(self.obj._motion_invalid)

    def test_wrong_nonce_rejected_while_normal_printing_continues(self):
        cmd=FakeGcmd('0'*64)
        self.obj.cmd_printing_began(cmd)
        self.assertFalse(self.obj._printing_began)
        self.assertTrue(self.obj._motion_invalid)
        self.assertTrue(any('NOT VERIFIED' in m for m in cmd.msgs))

    def test_raw_console_attempt_too_early_refused(self):
        self.sd['file_position']=self.begin_offset-2049
        self.obj.cmd_printing_began(FakeGcmd(self.nonce))
        self.assertFalse(self.obj._printing_began)
        self.assertTrue(self.obj._motion_invalid)

    def test_mismatched_sd_file_fingerprint_refused(self):
        self.path.write_bytes(self.bytes+b';tampered')
        self.obj.cmd_printing_began(FakeGcmd(self.nonce))
        self.assertFalse(self.obj._printing_began)
        self.assertTrue(self.obj._motion_invalid)

    def test_python39(self):
        for path in ('src/tools/rc16_postprint_inline_lifecycle_rc16.py',
                     'src/auto_xy_postprint_inline_motion_rc16.py'):
            self.assertTrue(ast.parse((ROOT/path).read_text(),
                                      feature_version=(3,9)).body)

if __name__=='__main__':unittest.main()
