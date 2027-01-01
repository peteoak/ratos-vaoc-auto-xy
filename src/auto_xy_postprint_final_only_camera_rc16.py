#!/usr/bin/env python3
"""RC16 offline FINAL-ONLY camera/VAOC integration candidate.

Adapted from the reviewed native VAOC two-readings camera worker. It
collects independent absolute final T0/T1 XY values and NEVER interprets
them as drift from the earlier camera epoch invalidated by RatOS homing.
A passed-in live event watchdog must independently prove protected source
identity, motors, no post-model home/off, cancellation and owner clearance.
This file is NOT installed and does not by itself grant optical movement.
Native RatOS macro entry restrictions remain to be physically qualified.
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
    "count","deadline","temp_guard_active","base","_vision_session_invalid")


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


def read_verified_final_context(gate,guard):
    """Fresh CURRENT machine state; never reuse pre-homing motor identity.

    The existing preprint camera matrix remains a stationary commissioned
    pixel-to-mm calibration, while its earlier XY error cannot be a drift
    baseline if there was subsequent homing. All observations made now are
    independently measured and require CURRENT homing and motor-health proof.
    """
    require(callable(guard),"Missing active protected file/cancel watchdog")
    guard()
    report=getattr(gate,'report',None)
    require(isinstance(report,dict) and report.get('mode')=='PRINT' and
            report.get('status') in (
                'CALIBRATED_AND_VAOC_EXITED',
                'MEASURE_ONLY_VERIFIED_AND_VAOC_EXITED'),
            'Original two-tool protected print never completed verification')
    session=getattr(gate,'_protected_session',None)
    require(isinstance(session,dict) and not session.get('invalid')
            and session.get('phase')=='FINISHING',
            'Authenticated protected print is not in finishing phase')
    require(getattr(gate,'protected_print_enabled',False) is True and
            gate.enabled() is True and not gate.busy,
            'Protected AutoXY controller not safely idle')
    matrix=_mat2(report.get('camera_transform'))
    offsets=report.get('final_offsets')
    require(isinstance(offsets,(list,tuple)) and len(offsets)==3 and
            all(type(x) in (int,float) and math.isfinite(x) for x in offsets),
            'Original post-calibration saved offsets missing')
    actual=gate.offsets()
    require(isinstance(actual,(list,tuple)) and len(actual)==3 and
            all(type(x) in (int,float) and math.isfinite(x) for x in actual) and
            max(abs(actual[i]-offsets[i]) for i in range(3))<=0.0001,
            'Saved nozzle offsets changed during protected print')
    require(not gate.flag('auto_xy_v2_fault') and
            not gate.flag('auto_xy_v2_in_progress'),
            'AutoXY fault or calibration in progress')
    require(not gate.sts('gcode_macro _VAOC').get('is_started'),
            'Native VAOC already active')
    require(all(axis in str(gate.sts('toolhead').get('homed_axes',''))
                for axis in 'xyz'),
            'Current XYZ homing not confirmed')
    require(gate.sts('print_stats').get('state')=='printing' and
            gate.sts('print_stats').get('filename')==session.get('filename')
            and gate.virtual_sd_active() is True,
            'Original protected virtual-SD file is not actively printing')
    motor=gate._motion_motor_signature()
    require(motor is not None and isinstance(motor,tuple) and
            len(motor)>0,
            'Current motion stepper monitoring unavailable or disabled')
    require(getattr(gate,'_commission_data',None) is not None,
            'Camera commissioning missing')
    gate.check_camera_temps()
    guard()
    return {
        'camera_transform':matrix,
        'expected_offsets':[float(x) for x in offsets],
        'origin_report':report.get('started_at'),
        'source_directory':str(getattr(gate,'directory',None) or ''),
        'current_motor_signature':motor,
        'preprint_baseline_comparable':False,
    }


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


def _centres_for_verified_postprint(captures):
    """Accepted six-frame T0/T1/T0 image centres for EACH camera pass.

    These are stationary-camera pixel coordinates, NOT machine XYZ. Each
    centre is the mean of the two already verified image readings; does
    not trigger a fresh photo, positioning move or controller offset.
    """
    require(isinstance(captures,list) and len(captures)==12,
            "Missing position-bearing postprint camera captures")
    positions=[]
    for k in (0,1):
        group=captures[6*k:6*k+6]
        expected=(0,0,1,1,0,0)
        require(all(isinstance(item,dict)
                    and item.get('tool')==expected[i]
                    and isinstance(item.get('label'),str)
                    and item['label'].startswith(POSTPRINT_LABELS[k]+'_')
                    for i,item in enumerate(group)),
                'Unexpected postprint nozzle camera position order')
        def mid(a,b):
            x=vector2(group[a].get('center_px'),'nozzle centre')
            y=vector2(group[b].get('center_px'),'nozzle centre')
            return [(x[i]+y[i])/2. for i in (0,1)]
        positions.append({
            't0_start_px':mid(0,1),
            't1_px':mid(2,3),
            't0_return_px':mid(4,5),
        })
    return positions


def execute_final_only_postprint_measurements(gate,gcmd,guard,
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
    state=read_verified_final_context(gate,guard)
    # Only preserve fields actually owned by the installed RC15 dev6 gate.
    # Earlier lab source required _motion_x_zero and _scale_axis_baselines,
    # but neither field exists in authoritative src/auto_xy_gate.py; this
    # caused the owner's verified 21:57 NOT_RUN before ANY camera movement.
    # Do not invent/write unused state fields on the live gate.
    for attr in REQUIRED_GATE_ATTRS:
        require(hasattr(gate,attr),"Unsupported gate runtime state "+attr)
    saved={attr:getattr(gate,attr) for attr in REQUIRED_GATE_ATTRS}
    # Every existing gate.camera capture and move already calls ensure_ok().
    # Wrap THAT prerequisite for the duration of the postprint operation so
    # a real CANCEL_PRINT entry immediately prevents the next image/move,
    # instead of checking only between the two six-frame measurements.
    saved_ensure_ok=gate.ensure_ok
    # The old controller's _vision_session_invalid latch refers to the
    # earlier camera epoch. DO NOT CLEAR it. A new motion event during
    # final-only measurement must be witnessed by the provided live guard
    # on EVERY move, image and tool change; also require present homing and
    # all motion steppers enabled without trusting homed_axes alone.
    def final_only_ensure_ok():
        guard()
        require(gate.printer.get_state_message()[1]=='ready',
                'Klipper ceased to be ready during final observation')
        require(gate.enabled() is True,'AutoXY disabled during observation')
        require(gate.reactor.monotonic()<=gate.deadline,
                'Final-only camera observation timed out')
        require(all(axis in str(gate.sts('toolhead').get('homed_axes',''))
                    for axis in 'xyz'),
                'Lost current XYZ homing during final observation')
        require(gate._motion_motor_signature()==state['current_motor_signature'],
                'Motion steppers changed during final camera observation')
        if gate.temp_guard_active:
            gate.check_camera_temps()
        guard()
    gate.ensure_ok=final_only_ensure_ok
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
            "measurement_type":"ABSOLUTE_FINAL_NOZZLE_XY",
            "preprint_baseline_comparable":False,
            "drift_since_print_start_mm":None,
            "original_print_report":state["source_directory"],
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
        # Preserve the original preprint invalidation latch. The active
        # signed print/event guard proves NEW motion events instead.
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
        # The updated gate records actual nozzle sensor readings at each
        # T0/T1/T0 pose of each of these two existing camera observations.
        # Source-bound, read-only telemetry. Older gates may not have it.
        pose_thermal=[]
        measurements=gate.report.get('measurements')
        if isinstance(measurements,list):
            for label in POSTPRINT_LABELS:
                matching=[m for m in measurements if isinstance(m,dict)
                          and m.get('label')==label]
                pose_thermal.append(
                    matching[-1].get('camera_pose_temperature_samples_c')
                    if len(matching)==1 else None)
        else:
            pose_thermal=[None,None]
        # Only accept already-verified SHA-bound camera data. Position
        # diagnostics are optional; never reject a valid optical result
        # merely because an older camera source omitted centre metadata.
        try:
            positions=_centres_for_verified_postprint(gate.report.get('captures'))
        except (PostPrintCameraRefused,TypeError,KeyError,ValueError):
            positions=None
        gate.report['camera_tool_centres_px']=positions
        gate.report['status']="POSTPRINT_OBSERVED_NO_OFFSET_CHANGE"
        gate.report['readings_mm']=readings
        gate.report['camera_capture_evidence']=evidence
        gate.report['captured_images']=files
        gate.save_report()
        result={
            "status":"OBSERVED_FINAL_ONLY",
            "native_vaoc_exit_verified":exited,
            "readings_xy_mm":readings,
            "camera_capture_evidence":evidence,
            "camera_tool_centres_px":positions,
            "postprint_camera_pose_temperature_samples_c":pose_thermal,
            "measurement_type":"ABSOLUTE_FINAL_NOZZLE_XY",
            "preprint_baseline_comparable":False,
            "drift_since_print_start_mm":None,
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
            "measurement_type":"ABSOLUTE_FINAL_NOZZLE_XY",
            "drift_since_print_start_mm":None,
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
