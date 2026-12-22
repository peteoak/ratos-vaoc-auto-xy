#!/usr/bin/env python3
"""RC16 supervised post-print CAMERA ADAPTER candidate (not installed).

This is the first real callable camera/VAOC integration candidate, unlike the
earlier pure state machines. It calls ONLY the existing AutoXY camera read,
two-axis +/-0.25mm backlash movement, T0/T1/T0 measurement and native RatOS
_VAOC_START/_VAOC_END procedures. It must be reached ONLY after a separate
source-pinned protected-print completion and cancellation controller qualifies
the specific owner-armed one-print session and safe camera travel. The caller
MUST pass a fresh watchdog check that is continuously valid.

No _VAOC_SET_TOOL, SAVE_VARIABLE, corrections, G-code offsets or homing. The
owner explicitly assumes collision clearance for a supervised chosen print;
this does NOT waive motion, camera/heat, state, file or cancellation checks.

Important: A VISIBLE post-print status is NOT the same as a print authorization,
and a successful offline mock test is not a qualification for live installation.
"""
import hashlib
import json
import math
import os
from pathlib import Path
import stat
import time

CAMERA_TIMEOUT_SECONDS=300.0
MAX_IMAGE_BYTES=12*1024*1024
EXPECTED_CAPTURES_PER_READING=6
POSTPRINT_LABELS=("postprint_xy_01","postprint_xy_02")
REQUIRED_GATE_ATTRS=("report","directory","phase","busy","active","delta",
    "count","deadline","temp_guard_active","base","_vision_session_invalid",
    "_motion_x_zero","_scale_axis_baselines")


class PostPrintCameraRefused(RuntimeError):
    pass


def require(value, message):
    if not value:
        raise PostPrintCameraRefused(message)


def vector2(value,name):
    require(isinstance(value,(list,tuple)) and len(value)==2
            and all(type(v) in (float,int) and math.isfinite(v) for v in value),
            "Missing/invalid "+name)
    return [float(x) for x in value]


def _mat2(value):
    require(isinstance(value,(list,tuple)) and len(value)==2,
            "No verified same-print camera matrix")
    a,b=vector2(value[0],"camera X row"),vector2(value[1],"camera Y row")
    det=a[0]*b[1]-a[1]*b[0]
    require(abs(det)>100. and all(100.<math.hypot(a[i],b[i])<800.
                                 for i in (0,1)),
            "Unsafe or degenerate printed-run camera matrix")
    return [a,b]


def read_verified_start(gate):
    """Read-only use ONLY this print's existing successful RC16 report."""
    report=getattr(gate,"report",None)
    require(isinstance(report,dict)
            and report.get('mode')=='PRINT'
            and report.get('status') in (
                'CALIBRATED_AND_VAOC_EXITED',
                'MEASURE_ONLY_VERIFIED_AND_VAOC_EXITED'),
            "No accepted fresh print-start AutoXY camera report")
    s=getattr(gate,'_protected_session',None)
    require(isinstance(s,dict) and not s.get('invalid')
            and s.get('phase')=='FINISHING',
            "AutoXY print never completed its authenticated guarded start")
    require(getattr(gate,'protected_print_enabled',False) is True
            and gate.enabled() is True and not gate.busy,
            "Protected AutoXY controller not safely idle")
    final=vector2(report.get("final_error_mm"),"verified preprint XY error")
    matrix=_mat2(report.get('camera_transform'))
    offsets=report.get('final_offsets')
    require(isinstance(offsets,(list,tuple)) and len(offsets)==3
            and all(type(v) in (float,int) and math.isfinite(v)
                    for v in offsets),
            "Missing saved offsets at end of pre-print verification")
    live=gate.offsets()
    require(isinstance(live,(list,tuple)) and len(live)==3
            and all(type(v) in (float,int) and math.isfinite(v)
                    for v in live)
            and max(abs(live[i]-offsets[i]) for i in range(3))<=0.0001,
            "Saved XY/Z offsets changed since fresh pre-print verification")
    require(not gate.flag('auto_xy_v2_fault')
            and not gate.flag('auto_xy_v2_in_progress'),
            "AutoXY fault/in-progress interlock still active")
    require(not gate.sts('gcode_macro _VAOC').get('is_started'),
            "Native VAOC already active before post-print diagnostics")
    require(all(axis in str(gate.sts('toolhead').get('homed_axes',''))
                for axis in 'xyz'),
            "End-of-print axes are not freshly homed")
    ps=gate.sts('print_stats')
    require(ps.get('state')=='printing'
            and isinstance(s.get('filename'),str)
            and ps.get('filename')==s.get('filename'),
            "Original protected print filename or running state changed before end diagnostic")
    require(gate.virtual_sd_active() is True,
            "Original protected virtual SD is no longer active")
    require(not getattr(gate,'_vision_session_invalid',False),
            "The verified run was invalidated by motor disable or rehome")
    current_motor_signature=gate._motion_motor_signature()
    require(s.get('motor_signature') is not None
            and current_motor_signature is not None
            and current_motor_signature==s.get('motor_signature'),
            "End-of-print motor enable signature differs from freshly verified start")
    require(getattr(gate,'_commission_data',None) is not None,
            "No active commissioned camera profile")
    # END_PRINT has already disabled heater targets at the preferred PARK hook.
    # Do NOT heat the tool or wait while G-Code cancellation is queued.
    gate.check_camera_temps()
    return {"start_error_mm":final,"camera_transform":matrix,
            "expected_offsets":[float(v) for v in offsets],
            "origin_report":report.get('started_at'),
            "source_directory":str(getattr(gate,'directory',None) or '')}


def _snapshot_directory(root):
    root=Path(root)
    require(root.is_dir() and not root.is_symlink(),
            "AutoXY report directory unavailable")
    for n in range(80):
        stem=time.strftime('%Y%m%d-%H%M%S')+"_postprint_"+("%02d"%n)
        dest=root/stem
        try:
            dest.mkdir(mode=0o700)
            return dest
        except FileExistsError:
            continue
    raise PostPrintCameraRefused("No unique postprint image report directory")


def _verify_capture(frame,directory,sha_set):
    """The worker SHA MUST match a fresh, regular, same-directory JPEG."""
    require(isinstance(frame,dict),"Invalid postprint camera source metadata")
    filename=frame.get('image')
    digest=frame.get('sha256')
    require(isinstance(filename,str)
            and len(filename)<=250
            and isinstance(digest,str) and len(digest)==64
            and all(c in "0123456789abcdef" for c in digest),
            "Incomplete post-print image provenance")
    path=Path(filename)
    require(path.parent.resolve()==directory.resolve()
            and not path.is_symlink(),"Camera photo escaped fresh report directory")
    initial=path.lstat()
    require(stat.S_ISREG(initial.st_mode) and initial.st_nlink==1
            and 0<initial.st_size<=MAX_IMAGE_BYTES,
            "Missing or unsafe postprint camera JPEG")
    h=hashlib.sha256()
    with path.open('rb') as stream:
        while True:
            buf=stream.read(1024*1024)
            if not buf:break
            h.update(buf)
        end=os.fstat(stream.fileno())
    require((initial.st_dev,initial.st_ino,initial.st_size,initial.st_mtime_ns)
            ==(end.st_dev,end.st_ino,end.st_size,end.st_mtime_ns)
            and h.hexdigest()==digest and digest not in sha_set,
            "Postprint JPEG changed, mismatched worker SHA or reused")
    sha_set.add(digest)
    return {
        "label":str(frame.get('label',''))[:100],
        "tool":frame.get('tool'),
        "sha256":digest,
        "file":path.name,
    }


def _collect_captures(report,directory):
    captures=report.get('captures')
    require(isinstance(captures,list)
            and len(captures)==2*EXPECTED_CAPTURES_PER_READING,
            "Two complete six-image T0/T1/T0 post-print measurements required")
    unique=set()
    provenance=[_verify_capture(item,directory,unique) for item in captures]
    for i in (0,1):
        sample=provenance[i*6:(i+1)*6]
        require([item['tool'] for item in sample]==[0,0,1,1,0,0],
                "Postprint capture order was not T0/T0/T1/T1/T0/T0")
        require(all(item['label'].startswith(POSTPRINT_LABELS[i])
                    for item in sample),
                "A post-print image belongs to a different measurement")
    # Two independent T0/T1 JPEG pairs for the outer state machine.
    evidence=[]
    for i in (0,1):
        sample=provenance[i*6:(i+1)*6]
        evidence.append({
            't0_sha256':sample[0]['sha256'],
            't1_sha256':sample[2]['sha256'],
            'completed_monotonic_s':report['reading_completed_monotonic_s'][i],
        })
    return evidence,provenance


def execute_two_postprint_measurements(gate,gcmd,guard,
                                       *, max_seconds=CAMERA_TIMEOUT_SECONDS):
    """Run the existing camera engine two times WITHOUT any offset change.

    This candidate physically moves via VAOC when invoked; must never be run
    from raw console, imported alone as a Klipper extra, or deployed without
    the separate authenticated one-use origin, cancellation, camera-temperature
    and owner-selected clearance integration. Incomplete VAOC exit is a
    high-severity recovery notice; this helper does not hide the condition.
    """
    require(callable(guard),"Missing authenticated postprint end watchdog")
    require(30.<=max_seconds<=CAMERA_TIMEOUT_SECONDS,
            "Invalid postprint watchdog duration")
    guard()
    state=read_verified_start(gate)
    for attr in REQUIRED_GATE_ATTRS:
        require(hasattr(gate,attr),"Unsupported gate runtime state "+attr)
    saved={attr:getattr(gate,attr) for attr in REQUIRED_GATE_ATTRS}
    # Every existing gate.camera capture and move already calls ensure_ok().
    # Wrap THAT prerequisite for the duration of the postprint operation so
    # a real CANCEL_PRINT entry immediately prevents the next image/move,
    # instead of checking only between the two six-frame measurements.
    saved_ensure_ok=gate.ensure_ok
    def postprint_guarded_ensure_ok():
        guard()
        saved_ensure_ok()
    gate.ensure_ok=postprint_guarded_ensure_ok
    initial_offset=list(state["expected_offsets"])
    directory=None
    entered=False
    exited=False
    raw_error=None
    result=None
    begin=gate.reactor.monotonic()
    try:
        directory=_snapshot_directory(gate.results)
        gate.report={
            "status":"POSTPRINT_MEASURING","mode":"POSTPRINT_DIAGNOSTIC",
            "baseline_xy_mm":state["start_error_mm"],
            "baseline_start_report":state["source_directory"],
            "camera_transform":state["camera_transform"],
            "measurement_only":True,
            "offsets_writes_authorized":False,
            "captures":[], "reading_completed_monotonic_s":[],
        }
        gate.directory=str(directory)
        gate.count=0
        gate.active=0
        gate.delta=[0.,0.]
        gate.base=[0.,0.,0.]
        gate.phase="POSTPRINT_DIAGNOSTIC"
        gate.deadline=begin+max_seconds
        gate.temp_guard_active=True
        # Never clear the original motor/rehome invalidation latch.
        gate._motion_x_zero={}
        gate._scale_axis_baselines={}
        gate.busy=True
        gate.save_report()
        guard()
        gate.ensure_ok()
        gate.run_gcode('_VAOC_START')
        entered=True
        gate.active=0
        gate.delta=[0.,0.]
        gate.base=list(gate.cp())
        gate.verify_pose()
        gate.report["native_vaoc_entered"]=True
        gate.save_report()
        readings=[]
        for index,label in enumerate(POSTPRINT_LABELS):
            guard()
            gate.ensure_ok()
            gate.check_camera_temps()
            r=vector2(gate.measure(state["camera_transform"],label),
                      "postprint T0/T1 error")
            gate.report['reading_completed_monotonic_s'].append(
                gate.reactor.monotonic())
            require(max(abs(gate.offsets()[j]-initial_offset[j])
                        for j in range(3))<=0.0001,
                    "Saved offsets changed unexpectedly during postprint camera measurements")
            gate.save_report()
            readings.append(r)
        guard()
        gate.select(0)
        gate.run_gcode('_VAOC_END')
        entered=False
        exited=True
        guard()
        require(not gate.sts('gcode_macro _VAOC').get('is_started'),
                "Native VAOC remained active after postprint exit")
        require(max(abs(gate.offsets()[j]-initial_offset[j])
                    for j in range(3))<=0.0001,
                "Saved offsets changed after postprint camera exit")
        evidence,files=_collect_captures(gate.report,directory)
        gate.report['status']="POSTPRINT_OBSERVED_NO_OFFSET_CHANGE"
        gate.report['readings_mm']=readings
        gate.report['camera_capture_evidence']=evidence
        gate.report['captured_images']=files
        gate.save_report()
        result={
            "status":"OBSERVED",
            "readings_xy_mm":readings,
            "camera_capture_evidence":evidence,
            "start_error_mm":state["start_error_mm"],
            "capture_count":len(files),
            "report_dir":str(directory),
            "elapsed_seconds":round(gate.reactor.monotonic()-begin,3),
            "printer_print_authorized":False,
            "offsets_modified":False,
            "commissioning_modified":False,
        }
    except (Exception,KeyboardInterrupt) as exc:
        raw_error=str(exc)
        if not entered:
            # A partially executed native macro may have entered VAOC before
            # raising, even if this Python call did not return.
            try:entered=gate.sts('gcode_macro _VAOC').get('is_started') is True
            except Exception:pass
        # In the common case of a camera-only failure, VAOC motion is still
        # healthy and its tracked position is known. Attempt normal native
        # exit, but ONLY while original cancellation/source origin remains
        # valid, motors are enabled and exact VAOC pose checks pass. If any
        # control proof is lost, refuse extra movement and require supervised
        # manual recovery instead of guessing.
        if entered and not exited:
            try:
                guard()
                gate.verify_pose()
                gate.move('x',0.)
                gate.move('y',0.)
                gate.select(0)
                gate.verify_pose()
                gate.run_gcode('_VAOC_END')
                require(not gate.sts('gcode_macro _VAOC').get('is_started'),
                        "Native VAOC remained active after diagnostic cleanup")
                exited=True
                entered=False
            except (Exception,KeyboardInterrupt) as cleanup_exc:
                raw_error+='; VAOC_EXIT_UNVERIFIED: '+str(cleanup_exc)
        if directory is not None and isinstance(getattr(gate,'report',None),dict):
            gate.report['status']="POSTPRINT_NOT_RUN"
            gate.report['error']=raw_error
            gate.report['native_vaoc_entered']=entered
            gate.report['native_vaoc_exited']=exited
            try:gate.save_report_best_effort()
            except Exception:pass
        # Only attempt native recovery when the whole start completed and the
        # current tool/pose is STILL trusted. A failed _VAOC_LOAD_TOOL, M400,
        # camera motion or motor fault means UNKNOWN pose: do not move.
        # A qualified live controller must clearly notify operator if VAOC
        # is left active. The normal RatOS END_PRINT still runs in a finally.
        result={
            "status":"NOT_RUN",
            "reason":raw_error,
            "native_vaoc_exit_verified":exited,
            "manual_vaoc_recovery_may_be_required":not exited and entered,
            "report_dir":str(directory) if directory else None,
            "printer_print_authorized":False,
            "offsets_modified":"UNVERIFIED_AFTER_FAULT",
            "commissioning_modified":False,
        }
    finally:
        gate.ensure_ok=saved_ensure_ok
        try:gate._stop_vision_process()
        except Exception:pass
        for attr,value in saved.items():
            if attr=='_vision_session_invalid':
                # Motor off/rehome may have occurred DURING the diagnostic.
                # Never erase a newer invalidation by restoring an old False.
                value=bool(value or getattr(gate,attr,False))
            setattr(gate,attr,value)
        # Existing pre-print report and post-print report are both retained.
        # No controller saved-offset method is ever called by the adapter.
    return result
