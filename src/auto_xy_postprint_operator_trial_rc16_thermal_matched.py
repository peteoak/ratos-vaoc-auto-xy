"""RC16 opt-in FINAL ABSOLUTE XY before native RatOS END_PRINT.

Owner-selected independent T0/T1 job; original protected START_PRINT six
gates and normal END_PRINT are unmodified. An authenticated inline command
observes fresh final two-tool XY independently of old pre-homing camera
epoch. Any actual home/stepper-disable AFTER authenticated model boundary
or DURING observation still blocks camera motion. No XY offsets written,
no automatic rehome, correction, forced motor enable or print bypass.
Native RatOS VAOC entry and finished-object travel need owner qualification.
"""
import logging
import math
import hmac
import hashlib
from pathlib import Path
import re
import sys

_SOURCE_DIR=str(Path(__file__).resolve().parent)
if _SOURCE_DIR not in sys.path:
    sys.path.insert(0,_SOURCE_DIR)
from auto_xy_postprint_rc16_supervised import PostPrintSession
from auto_xy_postprint_cancel_interceptor_rc16_lab import CancelIntentInterceptor
from auto_xy_postprint_user_end_hook_rc16 import OwnerEndParkInterceptor
from auto_xy_postprint_final_only_camera_rc16 import execute_final_only_postprint_measurements
from auto_xy_postprint_final_only_coordinator_rc16 import run_final_only_observation

_SHA=re.compile(r'^[0-9a-f]{64}$')
_NAME=re.compile(r'^__AutoXY_RC16_[a-zA-Z0-9_-]+\.gcode$')

def _accepted_preprint_camera_thermal_reference(report,band):
    """Same protected print's final verified camera T1-pose hotend readings.

    DO NOT use temperatures left at END_PRINT or arbitrary slicer targets.
    The fixed camera target is used where the preprint measurement actually
    matched that configured target. For other preprint strategies, the
    measured actual sensor values are the sole valid reference.
    """
    require(isinstance(report,dict) and report.get('mode')=='PRINT',
            'Missing authenticated preprint calibration report')
    final=report.get('final_error_mm')
    require(isinstance(final,(tuple,list)) and len(final)==2
            and all(type(v) in (int,float) and math.isfinite(v) for v in final),
            'Missing verified preprint XY reference')
    matching=[]
    for item in report.get('measurements',[]):
        if not isinstance(item,dict):
            continue
        err=item.get('error_mm')
        if (isinstance(err,(tuple,list)) and len(err)==2 and
                all(type(v) in (int,float) and math.isfinite(v)
                    for v in err) and
                max(abs(err[i]-final[i]) for i in range(2))<=1.e-5):
            matching.append(item)
    require(bool(matching),'No final preprint camera measurement matches XY proof')
    original=_thermal_pose_snapshot(matching[-1].get(
        'camera_pose_temperature_samples_c'),'t1')
    require(original is not None,
            'Final preprint nozzle sensor temperatures unavailable; '
            'matched-temperature postprint refused')
    values=original['actual_c']
    require(all(80.<=v<=150. for v in values),
            'Preprint camera temperatures cannot be safely reproduced')
    # The optical preprint reference comprised SIX frames over THREE
    # poses. A single matching T1 reading is insufficient if the other
    # original camera readings were thermally drifting.
    evidence=matching[-1].get('camera_pose_temperature_samples_c')
    require(isinstance(evidence,(tuple,list)) and len(evidence)==3,
            'Incomplete preprint temperature evidence')
    for index,(pose,tool) in enumerate((('t0_start',0),('t1',1),
                                        ('t0_return',0))):
        require(isinstance(evidence[index],dict) and
                evidence[index].get('pose')==pose and
                evidence[index].get('tool')==tool,
                'Invalid original VAOC thermal pose order')
        sample=_thermal_pose_snapshot(evidence,pose)
        require(sample is not None,
                'Missing original nozzle temperature at '+pose)
        require(all(abs(sample['actual_c'][i]-values[i])<=band
                    for i in (0,1)),
                'Original preprint camera temperatures were unstable; '
                'thermally matched comparison not established')
    return values


def _verify_matched_camera_thermal_result(result,reference,band):
    """Reject a final comparison unless EVERY camera pose was thermally matched.

    No new camera motion or correction, and no trust in average temperature
    concealing a bad single T0 or T1 image. Two independent postprint cycles
    comprise six tool poses in total.
    """
    require(isinstance(result,dict) and result.get('status')!='NOT_RUN',
            'Final optical observation unavailable')
    groups=result.get('postprint_camera_pose_temperature_samples_c')
    require(isinstance(groups,(tuple,list)) and len(groups)==2,
            'Postprint camera temperature evidence missing')
    actual_values=[]
    for group in groups:
        require(isinstance(group,(tuple,list)) and len(group)==3,
                'Incomplete postprint temperature evidence')
        for i,(pose,tool) in enumerate((('t0_start',0),('t1',1),
                                        ('t0_return',0))):
            row=group[i]
            require(isinstance(row,dict) and row.get('pose')==pose
                    and row.get('tool')==tool,
                    'Wrong postprint camera thermal pose order')
            actual=row.get('actual_c')
            require(isinstance(actual,(tuple,list)) and len(actual)==2
                    and all(type(v) in (int,float) and
                            math.isfinite(v) for v in actual),
                    'Invalid postprint nozzle thermistor sample')
            require(all(abs(float(actual[k])-reference[k])<=band
                        for k in (0,1)),
                    'Postprint camera temperatures changed outside '
                    'preprint matching band')
            actual_values.append([float(x) for x in actual])
    return actual_values


class PostprintRefusal(RuntimeError):
    pass

def require(condition,reason):
    if not condition:raise PostprintRefusal(reason)

def _camera_vector_mm(matrix,delta):
    """Convert stationary-camera pixel displacement to signed XY mm."""
    if not isinstance(matrix,(tuple,list)) or len(matrix)!=2:
        raise ValueError('Camera matrix unavailable')
    rows=[]
    for row in matrix:
        if not isinstance(row,(list,tuple)) or len(row)!=2 or any(
                type(x) not in (int,float) or not math.isfinite(x)
                for x in row):
            raise ValueError('Invalid camera matrix row')
        rows.append([float(x) for x in row])
    a,b=rows
    det=a[0]*b[1]-a[1]*b[0]
    if not math.isfinite(det) or abs(det)<=100:
        raise ValueError('Camera transform singular')
    return [(delta[0]*b[1]-a[1]*delta[1])/det,
            (a[0]*delta[1]-delta[0]*b[0])/det]


def _camera_point(value):
    if not isinstance(value,(list,tuple)) or len(value)!=2 or any(
            type(x) not in (float,int) or not math.isfinite(x)
            for x in value):
        raise ValueError('Camera nozzle centre not finite')
    return [float(x) for x in value]


def _original_preprint_centres_px(report):
    """Last independently VERIFIED preprint T0/T1/T0 camera measurement.

    Never assume the first camera images in calibration form the original
    print-start reference: use the final report measurement whose numerical
    XY error equals the persisted final_error_mm for THIS protected print.
    """
    measured=report.get('measurements')
    captures=report.get('captures')
    verified=_camera_point(report.get('final_error_mm'))
    if not isinstance(measured,list) or not isinstance(captures,list):
        raise ValueError('Preprint image evidence unavailable')
    matches=[m for m in measured if isinstance(m,dict)
             and isinstance(m.get('label'),str)
             and isinstance(m.get('error_mm'),(list,tuple))
             and len(m['error_mm'])==2
             and all(type(v) in (int,float) and math.isfinite(v)
                     for v in m['error_mm'])
             and max(abs(float(m['error_mm'][i])-verified[i])
                     for i in (0,1))<=0.00001]
    if not matches:
        raise ValueError('No matching verified preprint camera measurement')
    label=matches[-1]['label']
    points=[]
    for tag,tool in (('t0_start',0),('t1',1),('t0_return',0)):
        pair=[]
        for suffix in ('a','b'):
            items=[c for c in captures if isinstance(c,dict)
                   and c.get('label')==label+'_'+tag+'_'+suffix
                   and c.get('tool')==tool]
            if len(items)!=1:
                raise ValueError('Preprint nozzle images are incomplete')
            pair.append(_camera_point(items[0].get('center_px')))
        points.append([(pair[0][i]+pair[1][i])/2. for i in (0,1)])
    return {
        't0_px':[(points[0][i]+points[2][i])/2. for i in (0,1)],
        't1_px':points[1],
    }


def _detailed_tool_position_message(result,preprint_report):
    """Enhance verified final report with per-tool positions in T0-origin mm.

    Never substitute printer machine XYZ, saved offsets or the camera
    control point for measured optical tool locations.
    """
    try:
        post=result['postprint_tool_centres_px']
        if not isinstance(post,dict) or post.get(
                'coordinate_frame')!='STATIONARY_CAMERA_PIXELS' or post.get(
                'independent_measurements')!=2:
            return None
        pre=_original_preprint_centres_px(preprint_report)
        matrix=preprint_report.get('camera_transform')
        baseline=_camera_point(result['preprint_xy_mm'])
        final=_camera_point(result['final_xy_mm'])
        origin=_camera_point(pre['t0_px'])
        t1_pre=_camera_vector_mm(matrix,[
            pre['t1_px'][i]-origin[i] for i in range(2)])
        t0_post=_camera_vector_mm(matrix,[
            _camera_point(post['t0_px'])[i]-origin[i] for i in range(2)])
        t1_post=_camera_vector_mm(matrix,[
            _camera_point(post['t1_px'])[i]-origin[i] for i in range(2)])
        relative=[t1_post[i]-t0_post[i] for i in (0,1)]
        # The independent accepted camera measurement MUST corroborate the
        # reconstructed positions. Otherwise don't print false coordinates.
        if (max(abs(t1_pre[i]-baseline[i]) for i in (0,1))>.010
                or max(abs(relative[i]-final[i]) for i in (0,1))>.010):
            return None
        result['camera_origin']='VERIFIED_PREPRINT_T0_POSITION'
        result['nozzle_positions_relative_to_preprint_t0_mm']={
            'original_t0':[0.,0.],
            'preprint_t1':t1_pre,
            'postprint_t0':t0_post,
            'postprint_t1':t1_post,
        }
        result['t0_position_change_mm']=list(t0_post)
        result['t1_position_change_mm']=[
            t1_post[i]-t1_pre[i] for i in (0,1)]
        prefix='AutoXY postprint '+str(result['status'])
        epoch=(('same monitored homing epoch; observed alignment change')
            if result.get('preprint_baseline_comparable') is True
            else 'homing epoch unverified; alignment difference NOT proven drift')
        fmt=lambda pt:'X=%+.5f Y=%+.5f mm'%(pt[0],pt[1])
        return (
            prefix+
            '\nCamera position reference: PREPRINT T0 = X=0 Y=0 mm '
            '(optical XY origin, NOT machine XYZ).'+
            '\nBEFORE print: T0 '+fmt([0.,0.])+'; T1 '+fmt(t1_pre)+
            '\nAFTER print:  T0 '+fmt(t0_post)+'; T1 '+fmt(t1_post)+
            '\nT0 movement from original: '+fmt(t0_post)+
            '\nT1 movement from original: '+fmt(result['t1_position_change_mm'])+
            '\nT1 minus T0 nozzle offset: BEFORE '+fmt(baseline)+
            '; AFTER '+fmt(final)+
            '\nT1/T0 alignment difference: '+fmt(result['alignment_change_mm'])+
            ' ('+epoch+').'+
            '\nNormal RatOS END_PRINT follows.'
        )
    except (KeyError,TypeError,ValueError,OverflowError):
        return None


def _thermal_pose_snapshot(records,pose):
    """Read actual sensor temperatures at an accepted camera pose only.

    No heater target changes, no assumed equivalence with nozzle metal
    temperature, and no substitution of later START_PRINT/END_PRINT values.
    """
    if not isinstance(records,(tuple,list)) or len(records)!=3:
        return None
    matches=[row for row in records if isinstance(row,dict)
             and row.get('pose')==pose]
    if len(matches)!=1:
        return None
    sample=matches[0]
    actual=sample.get('actual_c')
    target=sample.get('target_c')
    if not (isinstance(actual,(tuple,list)) and len(actual)==2
            and isinstance(target,(tuple,list)) and len(target)==2):
        return None
    values=list(actual)+list(target)
    if (any(type(n) not in (int,float) or not math.isfinite(n)
            or n<0 or n>350 for n in values)):
        return None
    return {'actual_c':[float(n) for n in actual],
            'target_c':[float(n) for n in target]}


def _append_camera_temperature_evidence(result,preprint_report):
    """Display actual pre/post camera nozzle temperatures; never infer drift.

    Preprint sample is the final accepted camera alignment for THIS print.
    Postprint is the two independent final-only capture sets; use T1-pose
    timestamps as comparable points (both nozzle sensors are read together).
    """
    try:
        final_err=preprint_report['final_error_mm']
        measurements=preprint_report['measurements']
        if not (isinstance(measurements,list) and
                isinstance(final_err,(tuple,list)) and len(final_err)==2):
            return
        accepted=[item for item in measurements if isinstance(item,dict)
                  and isinstance(item.get('error_mm'),(tuple,list))
                  and len(item['error_mm'])==2
                  and all(type(a) in (int,float) and math.isfinite(a)
                          and abs(a-float(b))<=1.e-5
                          for a,b in zip(item['error_mm'],final_err))
                  and isinstance(item.get('label'),str)]
        if not accepted:
            return
        prior=_thermal_pose_snapshot(accepted[-1].get(
            'camera_pose_temperature_samples_c'),'t1')
        raw=result.get('postprint_camera_pose_temperature_samples_c')
        if not isinstance(raw,(tuple,list)) or len(raw)!=2:
            return
        current=[_thermal_pose_snapshot(row,'t1') for row in raw]
        if prior is None or any(row is None for row in current):
            return
        actual_pre=prior['actual_c']
        actual_post=[sum(row['actual_c'][i] for row in current)/2.
                     for i in range(2)]
        target_pre=prior['target_c']
        target_post=[sum(row['target_c'][i] for row in current)/2.
                     for i in range(2)]
        diff=[actual_post[i]-actual_pre[i] for i in range(2)]
        spread=[abs(current[1]['actual_c'][i]-current[0]['actual_c'][i])
                for i in range(2)]
        result['nozzle_camera_temperatures_c']={
            'preprint_actual_c':actual_pre,
            'preprint_target_c':target_pre,
            'postprint_actual_c':actual_post,
            'postprint_target_c':target_post,
            'postprint_two_cycle_spread_c':spread,
            'actual_change_c':diff,
            'sampling':'SENSOR_AT_T1_CAMERA_POSE',
            'matched_temperature_confirmed':all(abs(d)<=2. for d in diff),
        }
        detail=( '\nNozzle sensor temperatures AT camera: '
                'BEFORE T0 %.1f C T1 %.1f C; '
                'AFTER T0 %.1f C T1 %.1f C; '
                'change T0 %+.1f C T1 %+.1f C. '
                'Postprint heaters matched during camera; thermal readings are evidence, '
                'not proof of movement cause.'%
                (actual_pre[0],actual_pre[1],actual_post[0],actual_post[1],
                 diff[0],diff[1]))
        text=result.get('operator_visible_text')
        if isinstance(text,str):
            tail='\nNormal RatOS END_PRINT follows.'
            if tail in text:
                result['operator_visible_text']=text.replace(tail,detail+tail)
            else:
                result['operator_visible_text']=text+detail
    except (KeyError,IndexError,TypeError,ValueError,OverflowError):
        # Optional display failure must not change already proven final XY.
        return


def _camera_chamber_pose(records):
    """Extract authentic monotonic time/chamber air temperature at T1 image."""
    if not isinstance(records,(tuple,list)) or len(records)!=3:
        return None
    matches=[item for item in records if isinstance(item,dict)
             and item.get('pose')=='t1']
    if len(matches)!=1:
        return None
    item=matches[0]
    seconds=item.get('camera_pose_monotonic_s')
    if type(seconds) not in (int,float) or not math.isfinite(seconds) or seconds<=0:
        return None
    name=item.get('chamber_sensor')
    value=item.get('chamber_actual_c')
    chamber=None
    if (isinstance(name,str) and name.startswith('temperature_sensor chamber')
            and type(value) in (int,float) and math.isfinite(value)
            and -30<=value<=120):
        chamber={'sensor':name,'actual_c':float(value)}
    return {'monotonic_s':float(seconds),'chamber':chamber}


def _append_chamber_vaoc_elapsed_evidence(result,preprint_report):
    """Same Klipper process: pre final VAOC T1 -> first post VAOC T1.

    Exposes measured time and chamber readings independently of the T0/T1
    nozzle-temperature snapshot (which may be unavailable). Merely logs
    evidence; no heater command, correction or classification change.
    """
    try:
        measurements=preprint_report['measurements']
        final_xy=preprint_report['final_error_mm']
        if (not isinstance(measurements,list)
                or not isinstance(final_xy,(tuple,list))
                or len(final_xy)!=2):
            return
        matching=[row for row in measurements
                  if isinstance(row,dict)
                  and isinstance(row.get('error_mm'),(tuple,list))
                  and len(row['error_mm'])==2
                  and all(type(n) in (float,int) and math.isfinite(n)
                          and abs(n-float(v))<=1.e-5
                          for n,v in zip(row['error_mm'],final_xy))]
        if not matching:
            return
        pre=_camera_chamber_pose(matching[-1].get(
            'camera_pose_temperature_samples_c'))
        postdata=result.get('postprint_camera_pose_temperature_samples_c')
        if not isinstance(postdata,(tuple,list)) or len(postdata)!=2:
            return
        posts=[_camera_chamber_pose(group) for group in postdata]
        if pre is None or any(row is None for row in posts):
            return
        # Printer Klipper runtime never restarts inside a protected print.
        # Reject non-monotonic/replayed or absurd timestamps rather than
        # presenting a fabricated elapsed-print interval.
        times=[pre['monotonic_s'],posts[0]['monotonic_s'],
               posts[1]['monotonic_s']]
        if not (0 < times[1]-times[0]<=31*86400
                and 0<=times[2]-times[1]<=3600):
            return
        elapsed_s=round(times[1]-times[0],1)
        span_s=round(times[2]-times[1],1)
        prech=pre['chamber']
        postch=[row['chamber'] for row in posts]
        same_sensor=(prech is not None
            and all(ch is not None and ch['sensor']==prech['sensor']
                    for ch in postch))
        result['vaoc_chamber_time_evidence']={
            'elapsed_pre_to_first_post_camera_s':elapsed_s,
            'postprint_two_camera_readings_spread_s':span_s,
            'time_reference':'LAST_VERIFIED_PREPRINT_T1_TO_FIRST_POSTPRINT_T1',
            'chamber_sensor':prech['sensor'] if same_sensor else None,
            'preprint_chamber_actual_c':prech['actual_c'] if same_sensor else None,
            'postprint_chamber_actual_c':round(
                sum(ch['actual_c'] for ch in postch)/2.,2) if same_sensor else None,
            'chamber_change_c':round(
                (sum(ch['actual_c'] for ch in postch)/2.-prech['actual_c']),2)
                if same_sensor else None,
            'chamber_data_available':bool(same_sensor),
        }
        label=('%dh %dm %ds'%(
            int(elapsed_s//3600),int(elapsed_s%3600//60),int(elapsed_s%60)))
        line=('\nTime between VAOC camera measurements: '+label+
              ' (final preprint T1 image to first postprint T1 image).')
        if same_sensor:
            after=result['vaoc_chamber_time_evidence']['postprint_chamber_actual_c']
            delta=result['vaoc_chamber_time_evidence']['chamber_change_c']
            line+=('\nChamber air temperature (%s): BEFORE %.1f C; '
                   'AFTER %.1f C; change %+.1f C. '
                   'Recorded, not temperature-stabilised.'%
                   (prech['sensor'],prech['actual_c'],after,delta))
        else:
            line+=('\nChamber air temperature: unavailable or sensor '
                   'identity changed; no chamber drift conclusion.')
        prior=result.get('operator_visible_text')
        if isinstance(prior,str):
            tail='\nNormal RatOS END_PRINT follows.'
            if tail in prior:
                result['operator_visible_text']=prior.replace(tail,line+tail)
            else:
                result['operator_visible_text']=prior+line
    except (KeyError,IndexError,TypeError,ValueError,OverflowError):
        return


def attach_prepost_xy_comparison(final_result,preprint_report,*,reference_epoch_verified):
    """Non-motion diagnostic; append REAL preprint optical XY to final result.

    A printed-part comparison is useful even if a rehome occurred, but a
    difference across two unverified homing epochs is NOT proved thermal
    drift. The fresh successful final-only observation is never discarded
    because a historical preprint report is missing or malformed.
    """
    if not isinstance(final_result,dict) or final_result.get('status') not in (
            'FINAL_ALIGNMENT_IN_TOLERANCE',
            'FINAL_ALIGNMENT_OUT_OF_TOLERANCE','UNSTABLE'):
        return final_result
    result=dict(final_result)
    result['preprint_reference_available']=False
    result['preprint_reference_status']='MISSING_OR_INVALID'
    result['alignment_change_mm']=None
    result['drift_since_print_start_mm']=None
    if not isinstance(preprint_report,dict) or preprint_report.get('mode')!='PRINT' or (
            preprint_report.get('status') not in (
                'CALIBRATED_AND_VAOC_EXITED',
                'MEASURE_ONLY_VERIFIED_AND_VAOC_EXITED')):
        return result
    pre=preprint_report.get('final_error_mm')
    post=final_result.get('final_xy_mm')
    if (not isinstance(pre,(tuple,list)) or len(pre)!=2
            or not isinstance(post,(tuple,list)) or len(post)!=2
            or any(type(x) not in (int,float) or not math.isfinite(x)
                   for x in list(pre)+list(post))):
        return result
    previous=[float(x) for x in pre]
    present=[float(x) for x in post]
    difference=[present[i]-previous[i] for i in range(2)]
    result['preprint_reference_available']=True
    result['preprint_xy_mm']=previous
    result['alignment_change_mm']=difference
    result['preprint_reference_status']=('SAME_MONITORED_HOMING_EPOCH'
        if reference_epoch_verified is True else 'HOMING_EPOCH_NOT_PROVEN')
    result['preprint_baseline_comparable']=(reference_epoch_verified is True)
    if reference_epoch_verified is True:
        result['drift_since_print_start_mm']=list(difference)
    # Print both observed XY values and the actual measured numerical
    # difference. Do NOT call a difference drift without same-epoch proof.
    label=('change' if reference_epoch_verified is True else
           'difference (homing epoch unverified; NOT proven drift)')
    result['operator_visible_text']=(
        'AutoXY postprint '+str(result['status'])+
        ' pre XY X=%+.5f Y=%+.5f mm; final XY X=%+.5f Y=%+.5f mm; '
        '%s X=%+.5f Y=%+.5f mm. Normal RatOS END_PRINT follows.'%
        (previous[0],previous[1],present[0],present[1],label,
         difference[0],difference[1]))
    detailed=_detailed_tool_position_message(result,preprint_report)
    if detailed is not None:
        result['operator_visible_text']=detailed
    _append_camera_temperature_evidence(result,preprint_report)
    _append_chamber_vaoc_elapsed_evidence(result,preprint_report)
    return result

class AutoXYPostprintRC16:
    """One-job inline G-code diagnostic, no native END_PRINT manipulation."""
    def __init__(self,config):
        self.printer=config.get_printer()
        self.gcode=self.printer.lookup_object('gcode')
        self.reactor=self.printer.get_reactor()
        self.enabled=config.getboolean('enabled',False)
        # RatOS 2.1 native _START_VAOC explicitly assumes a non-printing
        # context and can MAYBE_HOME, clear G-code offsets and change IDEX.
        # The owner must independently qualify the installed macro profile
        # and completed-part clearance before enabling active-print VAOC.
        # Default OFF, including after a code-only upgrade.
        self._native_vaoc_active_print_qualified=config.getboolean(
            'native_vaoc_active_print_qualified',False)
        # The owner independently accepts responsibility for safe finished-
        # object clearance and permits an explicit ONE-PRINT diagnostic trial.
        # This does not assert physical commissioning. It still requires
        # unchanged native RatOS source fingerprints, current motors/homing,
        # authenticated generated G-code, cancel and owner ACK=1.
        self._operator_trial_available=config.getboolean(
            'operator_supervised_postprint_trial',True)
        self.max_end_seconds=config.getfloat('max_end_seconds',300.,
                                             minval=60.,maxval=300.)
        self.cooling_wait_seconds=config.getfloat('cooling_wait_seconds',220.,
                                                  minval=30.,maxval=260.)
        self.session=PostPrintSession()
        self.gate=None
        self._handoff=None
        self._prepared=None
        self._cancel=None
        self._end_hook=None
        self._cancelled=False
        self._owner_off=False
        self._in_measure=False
        self._done=False
        self._motion_invalid=False
        self._printing_began=False
        self._startup_event=None
        self._poststart_event=None
        self._start_motor_signature=None
        self._start_epoch=None
        self._start_offsets=None
        self._start_report=None
        self._terminal_nonce_verified=False
        self._end_hook_pending=False
        self._end_hook_nonce=None
        self._ready_seen=False
        self._registered=False
        self._ready_phase='NOT_READY'
        self._last_result=None
        self._next_print_refused=''
        self.gcode.register_command('AUTOXY_POSTPRINT_NEXT_ON',
                                    self.cmd_next_on)
        self.gcode.register_command('AUTOXY_POSTPRINT_NEXT_OFF',
                                    self.cmd_next_off)
        self.gcode.register_command('AUTOXY_POSTPRINT_STATUS',
                                    self.cmd_status)
        self.gcode.register_command('AUTOXY_POSTPRINT_MEASURE',
                                    self.cmd_measure)
        self.gcode.register_command('AUTOXY_POSTPRINT_PRINTING_BEGAN',
                                    self.cmd_printing_began)
        self.gcode.register_command('AUTOXY_POSTPRINT_END_HOOK',
                                    self.cmd_end_hook)
        self.printer.register_event_handler('klippy:ready',self._on_ready)
        # Preprint homing is ordinary and MUST NOT consume NEXT opt-in.
        for event in ('homing:home_rails_begin','stepper_enable:motor_off'):
            self.printer.register_event_handler(
                event,lambda *args,_ev=event:self._on_motion_event(_ev))
        self.printer.register_event_handler('klippy:shutdown',
                                            lambda *args:self._clear('SHUTDOWN'))

    def _on_ready(self):
        self._ready_seen=True
        self._activate_if_ready()

    def on_protected_handoff_armed(self):
        self._activate_if_ready()

    def _activate_if_ready(self):
        if self._registered:return
        if not self.enabled:
            self._ready_phase='DISABLED_BY_CONFIG'
            return
        if not self._ready_seen:return
        self.gate=self.printer.lookup_object('auto_xy_gate',None)
        self._handoff=self.printer.lookup_object('auto_xy_ratos_handoff_rc16',None)
        require(self.gate is not None and self._handoff is not None
                and getattr(self.gate,'protected_print_enabled',False),
                'Missing original protected AutoXY print-start gate')
        if not getattr(self._handoff,'installed',False):
            self._ready_phase='WAITING_FOR_PROTECTED_HANDOFF_READY'
            return
        require(getattr(self._handoff,'_postprint',None) is self,
                'Inline postprint must belong to actual protected handoff')
        # Keep ONLY the early cancel watcher, not any END_PRINT, PARK or
        # AutoXY print-start FINISH_GATE interception.
        interposer=CancelIntentInterceptor(self.gcode,self._cancel_requested)
        native_end=OwnerEndParkInterceptor(
            self.gcode,self.printer,self.cmd_end_hook)
        try:
            interposer.install()
            require(interposer.healthy(),
                    'Cancel safety guard unavailable')
            native_end.install()
            require(native_end.healthy(),
                    'Original empty RatOS user END_PRINT park hook unavailable')
            self._cancel=interposer
            self._end_hook=native_end
            self._registered=True
            self._ready_phase='INLINE_COMMAND_ARMED'
        except Exception:
            try:native_end.uninstall()
            except Exception:logging.exception('End hook restoration failed')
            try:interposer.uninstall()
            except Exception:logging.exception('Cancel hook restoration failed')
            self._ready_phase='NATIVE_END_HOOK_REFUSED'
            raise

    def get_status(self,eventtime):
        state=self.session.status()
        return {
            'enabled':bool(self.enabled),
            'hook_installed':bool(self._registered),
            'ready_phase':self._ready_phase,
            'inline_command_registered':bool(self._registered),
            'terminal_position_proof':'SIGNED_INLINE_ANCHOR_V2',
            'printing_start_marker':'AUTHENTICATED_PRINTING_BEGAN_V1',
            'postprint_measurement_type':'ABSOLUTE_FINAL_XY_V1',
            'native_vaoc_active_print_qualified':bool(
                self._native_vaoc_active_print_qualified),
            'operator_supervised_postprint_trial_available':bool(
                self._operator_trial_available),
            'native_macro_source_fingerprints_match':bool(
                self._native_fingerprints_match()),
            'original_end_hook_registered':bool(
                self._end_hook and self._end_hook.healthy()),
            'end_hook_pending':bool(self._end_hook_pending),
            'printing_began':bool(self._printing_began),
            'startup_motion_event':None if self._startup_event is None
                                   else self._startup_event.get('event'),
            'poststart_motion_event':None if self._poststart_event is None
                                     else self._poststart_event.get('event'),
            'replaces_end_print':False,
            'replaces_finish_gate':False,
            'next_print_armed':bool(state['next_print_armed']),
            'owner_mechanical_clearance_ack':bool(
                state['supervised_owner_clearance_ack']),
            'active_postprint_session':bool(self._in_measure),
            'cancel_entry_guard_healthy':bool(self._cancel and self._cancel.healthy()),
            'last_result':None if self._last_result is None
                            else self._last_result.get('status'),
        }

    def _native_fingerprints_match(self):
        """Owner-observed native RatOS macros only; no source disclosure."""
        expected={
            'END_PRINT':'ccb4189182322ce0d1d4',
            '_VAOC_START':'b5f4a51f6c7e67374be7',
            '_START_VAOC':'ed1d9974e32e3ecd63ca',
            '_VAOC_END':'64d8d63c6025701c1288',
            '_VAOC_LOAD_TOOL':'1650e031854280852da6',
            '_VAOC_MOVE':'651c6b1ee34536dde580',
        }
        try:
            config=self.printer.lookup_object('configfile').get_status(
                self.reactor.monotonic()).get('config',{})
            for name,prefix in expected.items():
                item=config.get('gcode_macro '+name,{})
                source=item.get('gcode')
                if not isinstance(source,str) or (
                        hashlib.sha256(source.encode('utf8')).hexdigest()
                        [:len(prefix)]!=prefix):
                    return False
            hook=config.get('gcode_macro _USER_END_PRINT_PARK',{})
            return isinstance(hook.get('gcode'),str) and not hook['gcode'].strip()
        except Exception:
            return False

    def _owner_supervised_trial_eligible(self):
        """One-run ACK plus exact macros; NOT a mechanical clearance claim."""
        try:
            return (self._operator_trial_available is True
                and self.session.status()['supervised_owner_clearance_ack'] is True
                and self._native_fingerprints_match())
        except Exception:
            return False

    def _idle(self):
        if not self._registered or self._prepared is not None:
            return False
        stats=self.gate.sts('print_stats')
        sd=self.printer.lookup_object('virtual_sdcard').get_status(
            self.reactor.monotonic())
        return (stats.get('state') in ('standby','complete','cancelled','error')
                and sd.get('is_active') is False and
                not self.gate.busy and not self._handoff.busy
                and not self.gate.sts('gcode_macro _VAOC').get('is_started')
                and not self.gate.flag('auto_xy_v2_fault')
                and not self.gate.flag('auto_xy_v2_in_progress'))

    def cmd_next_on(self,gcmd):
        require(self.enabled and self._registered,
                'Inline postprint command not installed')
        require(self._native_fingerprints_match(),
                'Original loaded VAOC/END_PRINT macro fingerprints changed; '
                'owner trial requires re-review')
        require(gcmd.get_int('ACK',0,minval=0,maxval=1)==1,
                'Owner must acknowledge safe physical camera travel ACK=1')
        try:
            self.session.arm_next(printer_idle=self._idle(),
                protected_recovery_pending=False,
                supervised_operator_clearance_ack=True)
        except Exception as e:
            raise gcmd.error('Postprint cannot arm: '+str(e))
        self._owner_off=False
        self._cancelled=False
        self._done=False
        gcmd.respond_info('AutoXY inline postprint armed for next eligible '
             'independent two-tool print. Native END_PRINT remains original.')

    def cmd_next_off(self,gcmd):
        self._owner_off=True
        self.session.off()
        gcmd.respond_info('AutoXY postprint OFF; normal protected printing '
                          'and native RatOS END_PRINT are unchanged.')

    def cmd_status(self,gcmd):
        s=self.get_status(self.reactor.monotonic())
        gcmd.respond_info('AutoXY inline postprint: ready=%s next=%s '
              'clearance_ack=%s active=%s end_print_original=%s last=%s'%
              (s['inline_command_registered'],s['next_print_armed'],
               s['owner_mechanical_clearance_ack'],
               s['active_postprint_session'],not s['replaces_end_print'],
               s['last_result']))

    def wants_next_print(self):
        # A reservation belongs to exactly ONE selected file. Never allow
        # that still-armed RAM flag to opt a second job into the diagnostic.
        return bool(self.enabled and self._registered and
                    self._prepared is None and
                    self.session.status()['next_print_armed'])

    def consume_ineligible_print(self,why):
        if self.session.status()['next_print_armed']:
            self.session.off()
            self._last_result={'status':'SKIPPED','reason':str(why)[:150]}
            self._next_print_refused=str(why)[:150]

    def accept_prepared_print(self,*,stage_name,output_sha256,seal,
                              fingerprint,original):
        require(self.wants_next_print(),'Owner postprint NEXT not armed')
        require(isinstance(stage_name,str) and _NAME.fullmatch(stage_name)
                and isinstance(output_sha256,str) and _SHA.fullmatch(output_sha256),
                'Invalid protected source identity')
        require(seal.get('stage_name')==stage_name
                and seal.get('final_postprint_sha256')==output_sha256
                and seal.get('postprint_wrapper_command')=='AUTOXY_POSTPRINT_MEASURE'
                and seal.get('native_end_print_preserved_verbatim') is True
                and isinstance(seal.get('postprint_terminal_nonce'),str)
                and _SHA.fullmatch(seal['postprint_terminal_nonce'])
                and list(seal.get('verified_fingerprint',[]))==list(fingerprint),
                'Untrusted inline prepared-file receipt')
        require(self._prepared is None and not self._in_measure,
                'Another selected inline postprint print exists')
        self._prepared={
            'filename':stage_name,
            'sha':output_sha256,
            'nonce':seal['postprint_terminal_nonce'],
            'fingerprint':list(fingerprint),
            'original':original,
        }
        self._cancelled=False
        self._motion_invalid=False
        self._printing_began=False
        self._startup_event=None
        self._poststart_event=None
        self._done=False

    def begin_native_sd_open(self,filename):
        # Compatibility with the later, still protected PR58 handoff.  The
        # inline design intentionally does NOT bind or clear its one-shot
        # consent on native virtual-SD reset, because no ending wrapper
        # can now lose its token during preprint homing. The protected
        # coordinator already permits exactly one authenticated file open.
        require(self._prepared is not None
                and filename==self._prepared['filename']
                and self._handoff is not None and self._handoff.busy
                and self._registered,
                'Unexpected native SD file-open for inline postprint')

    def end_native_sd_open(self):
        # There is no reset exception to leave armed. Backward-compatible
        # no-op only for exact reviewed PR58 handoff source.
        return None

    def discard_unselected_print(self,why):
        self._clear(why)

    def _clear(self,why):
        self.session.abandon(why)
        self.session.off()
        self._prepared=None
        self._in_measure=False
        self._start_motor_signature=None
        self._start_epoch=None
        self._start_offsets=None
        self._start_report=None
        self._terminal_nonce_verified=False
        self._end_hook_pending=False
        self._end_hook_nonce=None
        self._printing_began=False
        self._next_print_refused=str(why)[:150]

    def _cancel_requested(self):
        self._cancelled=True
        self._clear('OWNER_CANCELLED')
        self._last_result={'status':'NOT_RUN','reason':'Owner cancellation'}

    def _on_motion_event(self,event):
        # The original protected gate marks FINISHING before RatOS finishes
        # native post-bed Beacon/hotend startup. A real stepper-disable or
        # homing event AFTER optical calibration cannot be ignored. Record
        # its exact provenance instead of a mysterious boolean, and allow
        # printer's own normal END_PRINT to proceed without diagnostic.
        session=getattr(self.gate,'_protected_session',None)
        if not (self._prepared is not None and isinstance(session,dict)
                and session.get('filename')==self._prepared['filename']):
            return
        if session.get('phase') not in (
                'AUTO_VERIFIED','MANUAL_AUTHORIZED','GUARD_CONSUMED',
                'FINISHING'):
            return
        reason={'event':event,'phase':session.get('phase'),
                'printing_began':bool(self._printing_began)}
        if self._printing_began:
            self._poststart_event=reason
        else:
            self._startup_event=reason
        self._motion_invalid=True

    @staticmethod
    def _inspect_start_marker(path,nonce):
        """Read-only nonce marker exactly after sixth protected FINISH gate."""
        expected=('AUTOXY_POSTPRINT_PRINTING_BEGAN TOKEN='+nonce).encode('ascii')
        marker_offset=None
        finish_count=0
        count=0
        previous=b''
        offset=0
        # Do not scan an entire potentially 512-MB printed file on the
        # Klipper reactor when the start marker is near the original
        # six-gate prefix. The authenticated worker proves uniqueness
        # across the entire SHA-validated file; this is a fast prefix
        # position check, not another digest pass.
        max_prefix=32*1024*1024
        with path.open('rb') as f:
            for line in f:
                require(len(line)<=2*1024*1024,
                        'Oversized protected print header line')
                require(offset+len(line)<=max_prefix,
                        'Protected print-start marker beyond safe prefix')
                plain=line.split(b';',1)[0].strip()
                token=plain.split(None,1)[0].upper() if plain else b''
                if token==b'AUTOXY_PRINT_FINISH':
                    finish_count+=1
                if token==b'AUTOXY_POSTPRINT_PRINTING_BEGAN':
                    require(plain==expected and marker_offset is None and
                            finish_count==1 and previous.startswith(
                            b'AUTOXY_PRINT_FINISH '),
                            'Untrusted inline printing-start marker')
                    marker_offset=offset
                    count+=1
                elif plain.startswith(b'AUTOXY_POSTPRINT_PRINTING_BEGAN'):
                    raise PostprintRefusal('Malformed inline printing-start marker')
                if plain:
                    previous=plain
                offset+=len(line)
                if marker_offset is not None:
                    break
        require(count==1 and finish_count==1 and marker_offset is not None,
                'Missing unique authenticated model-printing boundary')
        return marker_offset

    def cmd_printing_began(self,gcmd):
        """Executed by one approved file line after native START_PRINT."""
        try:
            require(not self._printing_began and not self._done
                    and not self._cancelled and not self._owner_off
                    and self._prepared is not None,
                    'No eligible one-use print start boundary')
            p=self._prepared
            token=gcmd.get('TOKEN','')
            require(isinstance(token,str) and
                    hmac.compare_digest(token,p['nonce']),
                    'Wrong postprint printing-start nonce')
            sd=self._selected_live(terminal=False)
            path=Path(sd['file_path'])
            where=self._inspect_start_marker(path,p['nonce'])
            require(sd['file_position']>=max(0,where-2048),
                    'Printing-start marker not yet reached in selected file')
            self._printing_began=True
            # RatOS may home during print preparation before this signed
            # model-start boundary. That invalidates the OLD preprint
            # drift reference, but a NEW final-only T0/T1 absolute camera
            # measurement can still be eligible if current homing, motors,
            # camera, nonce and owner ACK remain verified.
            if self._startup_event is not None:
                gcmd.respond_info(
                    'AutoXY: pre-model homing invalidated old XY drift '
                    'baseline; optional final-only alignment check '
                    'remains eligible with current motor and source guards.')
        except Exception as err:
            # Optional instrumentation must never interrupt normal printing.
            self._motion_invalid=True
            self._poststart_event={'event':'PRINT_START_MARKER_REFUSED',
                                   'reason':type(err).__name__}
            try:gcmd.respond_info('AutoXY postprint start marker NOT VERIFIED: '
                                  +str(err)[:150]
                                  +'; print continues with original END_PRINT.')
            except Exception:pass

    @staticmethod
    def _inspect_original_terminal(path,nonce):
        """One exact signed inline command, immediately preceding native END.

        Strictly read-only. Retains all comments after END_PRINT, permits
        only a single bounded progress M73 afterward, refuses any other
        executable G-code. The original protected handoff already
        established the full SHA256, filename and inode before printing.
        """
        expected=('AUTOXY_POSTPRINT_MEASURE TOKEN='+nonce).encode('ascii')
        require(len(nonce)==64 and all(c in '0123456789abcdef' for c in nonce),
                'Invalid prepared inline diagnostic identity')
        seen=0
        end_count=0
        end_seen=False
        offset=0
        marker_offset=None
        prev_code=b''
        trailing_progress=0
        max_bytes=512*1024*1024
        require(0<path.stat().st_size<=max_bytes,
                'Untrusted protected file size')
        with path.open('rb') as stream:
            for line in stream:
                require(len(line)<=2*1024*1024,
                        'Untrusted oversized G-code line')
                stripped=line.split(b';',1)[0].strip()
                token=stripped.split(None,1)[0].upper() if stripped else b''
                if token==b'AUTOXY_POSTPRINT_MEASURE':
                    require(stripped==expected and seen==0 and
                            not end_seen,
                            'Unexpected inline measurement command')
                    seen+=1
                    marker_offset=offset
                elif token==b'END_PRINT':
                    require(stripped.upper()==b'END_PRINT' and
                            seen==1 and not end_seen and
                            prev_code==expected,
                            'Original END_PRINT not immediately after signed diagnostic')
                    end_count+=1
                    end_seen=True
                elif end_seen and stripped:
                    # RatOS/Orca convention: optional final progress report
                    # after END_PRINT; no other motion/heating/cancel/start.
                    import re
                    require(trailing_progress==0 and
                            re.fullmatch(
                                rb'M73\s+P(?:100|[1-9]?\d)'
                                rb'(?:\s+R(?:0|[1-9]\d{0,5}))?',
                                stripped,re.I) is not None,
                            'Unexpected executable G-code after native END_PRINT')
                    trailing_progress+=1
                if stripped:
                    prev_code=stripped
                offset+=len(line)
                require(offset<=max_bytes,'Protected footer scan oversize')
        require(seen==1 and end_count==1 and marker_offset is not None,
                'No unique inline terminal and native END_PRINT')
        return marker_offset

    def _selected_live(self,terminal=True):
        require(self._prepared is not None,'No selected inline diagnostic')
        now=self.reactor.monotonic()
        stats=self.gate.sts('print_stats')
        sd=self.printer.lookup_object('virtual_sdcard').get_status(now)
        p=self._prepared
        require(stats.get('state')=='printing'
                and stats.get('filename')==p['filename']
                and sd.get('is_active') is True
                and Path(str(sd.get('file_path') or '')).name==p['filename'],
                'Selected verified virtual-SD file no longer active')
        # The protected worker allows large NON-EXECUTABLE RatOS/Orca
        # comments after original END_PRINT (e.g. thumbnail/metadata).
        # On an actual operator print the signed command had 67,377 bytes
        # after it, so file_size-file_position<=2048 incorrectly treated
        # legitimate terminal G-code as an early/console command.
        #
        # Anchor to the UNIQUE exact signed command immediately BEFORE
        # original END_PRINT instead. The file was SHA+inode-verified by
        # the handoff before selection; this read-only scan additionally
        # establishes the precise byte offset and legal footer ordering.
        require(type(sd.get('file_size')) is int and
                type(sd.get('file_position')) is int and
                sd['file_size']>=0 and
                0<=sd['file_position']<=sd['file_size'],
                'Invalid virtual SD execution position')
        path=Path(str(sd.get('file_path') or ''))
        require(path.is_file() and not path.is_symlink(),
                'Untrusted virtual SD file')
        st=path.stat()
        require([st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns]
                ==p['fingerprint'] and sd['file_size']==st.st_size,
                'Protected G-code was modified after selection')
        if not terminal:
            return sd
        if 'inline_terminal_start' not in p:
            p['inline_terminal_start']=self._inspect_original_terminal(
                path,p['nonce'])
        # Allow a bounded 2 KiB reporting lag before signed line. Klipper
        # may read ahead (including a large comments-only footer), so
        # using distance from EOF is not a reliable terminal proof.
        require(sd['file_position']>=max(
                    0,p['inline_terminal_start']-2048),
                'Not yet at the signed protected inline command')
        protected=self.gate._protected_session
        require(isinstance(protected,dict)
                and protected.get('phase')=='FINISHING'
                and protected.get('filename')==p['filename']
                and not protected.get('invalid'),
                'Original six-gate print-start protection not verified')
        require(not self.gate.flag('auto_xy_v2_fault')
                and not self.gate.flag('auto_xy_v2_in_progress'),
                'Original AutoXY fault active')
        return sd

    def _final_watchdog(self):
        """Current protected file/nonce, current steppers and cancellation.

        A PRE-marker home invalidates the OLD drift baseline but does not
        forbid a fresh absolute final measurement. A real model-time or
        camera-time home/motor-off still forbids any further camera motion.
        """
        self._selected_live()
        require(self._in_measure and self._printing_began and self._done,
                'Final-only diagnostic not in authenticated end section')
        require(not self._cancelled and not self._owner_off and
                self._cancel is not None and self._cancel.healthy() and
                self._end_hook is not None and self._end_hook.healthy(),
                'Cancel or owner OFF invalidated final-only observation')
        require(self._poststart_event is None,
                'Post-model motor/homing event invalidated final-only alignment: '
                +str((self._poststart_event or {}).get('event','UNKNOWN')))
        require(self._start_motor_signature is not None and
                self.gate._motion_motor_signature()==self._start_motor_signature,
                'Current motion motors changed since final-only checkpoint')
        require(all(x in str(self.gate.sts('toolhead').get('homed_axes',''))
                    for x in 'xyz'),
                'Current XYZ homing lost before final-only camera motion')
        require(self._start_offsets is not None and
                max(abs(self.gate.offsets()[i]-self._start_offsets[i])
                    for i in range(3))<=0.0001,
                'Original saved nozzle offsets changed')
        require(not self.gate.flag('auto_xy_v2_fault') and
                not self.gate.flag('auto_xy_v2_in_progress'),
                'Original protected AutoXY fault active')
        return None

    def _final_live_evidence(self):
        self._final_watchdog()
        report=self.gate.report
        protected=self.gate._protected_session
        active=self.session.status()
        temperature_safe=True
        try:self.gate.check_camera_temps()
        except Exception:temperature_safe=False
        vaoc=bool(self.gate.sts('gcode_macro _VAOC').get('is_started'))
        # During THIS ONE camera observer, native _VAOC_START is expected.
        # It must never be used to authenticate another VAOC session.
        ours=(self._in_measure and
              getattr(self.gate,'phase',None)=='POSTPRINT_DIAGNOSTIC'
              and self._prepared is not None)
        matrix=(report or {}).get('camera_transform') if isinstance(report,dict) else None
        if matrix is None and isinstance(self._start_report,dict):
            matrix=self._start_report.get('camera_transform')
        return {
            'opted_in':bool(active['next_print_armed']),
            'same_protected_file':bool(
                protected and protected.get('phase')=='FINISHING'
                and protected.get('filename')==self._prepared['filename']
                and not protected.get('invalid')),
            'inline_nonce_verified':bool(self._terminal_nonce_verified),
            'original_print_start_verified':bool(
                self._start_report and self._start_report.get('mode')=='PRINT'
                and self._start_report.get('status') in
                    ('CALIBRATED_AND_VAOC_EXITED',
                     'MEASURE_ONLY_VERIFIED_AND_VAOC_EXITED')),
            'model_start_marker_verified':bool(self._printing_began),
            'print_state':'printing',
            'sd_active':True,
            'native_vaoc_idle':not vaoc or ours,
            'xyz_homed':all(x in str(self.gate.sts('toolhead').get('homed_axes',''))
                            for x in 'xyz'),
            'all_motion_motors_enabled':self.gate._motion_motor_signature()
                                         is not None,
            'motor_monitor_proven':bool(
                getattr(self.gate,'_reuse_motor_callbacks_ready',False)),
            'active_homing':bool(self._poststart_event),
            'motion_event_since_model_start':(
                None if self._poststart_event is None else
                self._poststart_event.get('event')),
            'cancel_requested':self._cancelled,
            'klipper_ready':self.printer.get_state_message()[1]=='ready',
            'camera_commissioned':bool(self.gate._commission_data),
            'camera_temperature_safe':temperature_safe,
            'camera_vision_ready':bool(self.gate._commission_data),
            'camera_transform_valid':bool(isinstance(matrix,(list,tuple))
                                          and len(matrix)==2),
            'same_saved_offsets':True,
            'clearance_acknowledged':bool(
                active['supervised_owner_clearance_ack']),
            'report_is_print_start':bool(self._start_report),
            'original_end_print_preserved':True,
        }

    def _match_preprint_camera_temps(self,begin):
        """Thermally match existing verified preprint camera T0/T1 values.

        Reuse gate thermal stability parameters, target and measured caps;
        NEVER heat above commissioned camera limits, bypass cancellation or
        take images before both nozzle thermistors are stable. No changes
        to printer bed/chamber targets or the original RatOS END_PRINT.
        """
        self._final_watchdog()
        band=float(self.gate.thermal_band)
        reference=_accepted_preprint_camera_thermal_reference(
            self._start_report,band)
        stable=float(self.gate.thermal_stable_seconds)
        timeout=float(self.gate.thermal_wait_seconds)
        pair=float(self.gate.camera_temp_pair_tolerance)
        require(all(math.isfinite(x) and x>0 for x in
                    (band,stable,timeout,pair)),
                'Invalid existing AutoXY thermal stability settings')
        require(abs(reference[0]-reference[1])<=pair,
                'Preprint nozzle temperatures were not mutually matched; '
                'cannot qualify a controlled postprint comparison')
        # Fixed mode: the existing AutoXY fixed-camera variables own the
        # targets. If the actual preprint record differs from them, refuse,
        # rather than pretend identical configured targets mean identical
        # physical thermal conditions.
        targets=list(reference)
        if self.gate.selected_thermal_mode()=='fixed':
            configured=self.gate.selected_thermal_values('fixed')
            require(len(configured)==2 and all(
                abs(reference[i]-configured[i])<=band for i in (0,1)),
                'Preprint camera temperatures did not match the existing '
                'configured fixed T0/T1 targets')
            targets=list(configured)
        require(all(80.<=t<=self.gate.max_camera_target_temp
                    and t+band<=self.gate.max_camera_nozzle_temp
                    for t in targets),
                'Preprint camera targets exceed configured camera safety caps')
        target_deadline=begin+min(timeout,
            self.max_end_seconds-90.-stable)
        require(target_deadline>self.reactor.monotonic()+stable,
                'Insufficient protected end-print time for heating and VAOC')
        # Heater changes occur ONLY after authenticated native end hook.
        # Motors remain enabled; the original END_PRINT still owns the
        # final park and unconditional M84. Never persist these targets.
        self._postprint_heaters_touched=True
        for tool,target in enumerate(targets):
            self._final_watchdog()
            self.gcode.run_script_from_command('M104 T%d S%.2f'%(
                tool,target))
        stable_since=None
        while True:
            self._final_watchdog()
            now=self.reactor.monotonic()
            # A just-finished print can be >200C. Read the temperatures
            # while cooling, but NEVER call camera/photo actions until the
            # real measured and target safety caps are met. check_camera_temps
            # intentionally raises above the camera limit, so it is called
            # only after the hot nozzles have cooled sufficiently.
            states=self.gate.nozzle_states()
            actual=[float(states[k]['temperature']) for k in
                    ('extruder','extruder1')]
            current_targets=[float(states[k]['target']) for k in
                             ('extruder','extruder1')]
            require(all(math.isfinite(v) for v in actual+current_targets),
                    'Missing nozzle temperature during postprint stabilisation')
            require(all(abs(current_targets[i]-targets[i])<=.5
                        for i in (0,1)),
                    'Unexpected heater target change during postprint VAOC')
            within_camera_limits=(all(
                actual[i]<=self.gate.max_camera_nozzle_temp and
                current_targets[i]<=self.gate.max_camera_target_temp
                for i in (0,1)))
            matched=(within_camera_limits and
                     all(abs(actual[i]-reference[i])<=band and
                         abs(actual[i]-targets[i])<=band for i in (0,1))
                     and abs(actual[0]-actual[1])<=pair)
            if matched:
                # Explicit independent cap guard immediately before the
                # stability timer can complete. Previous high hotend
                # readings are allowed only while cooling, not for VAOC.
                self.gate.check_camera_temps()
                if stable_since is None:
                    stable_since=now
                if now-stable_since>=stable:
                    return {'reference_actual_c':list(reference),
                            'target_c':list(targets),
                            'stability_seconds':stable,
                            'band_c':band,
                            'actual_ready_c':list(actual)}
            else:
                stable_since=None
            require(now<target_deadline,
                    'Postprint thermal matching timed out; preprint '
                    'T0 %.1f T1 %.1f C; current T0 %.1f T1 %.1f C'%(
                        reference[0],reference[1],actual[0],actual[1]))
            self.reactor.pause(min(target_deadline,now+.5))

    def cmd_measure(self,gcmd):
        """File-authenticated terminal marker ONLY. No camera movement here."""
        try:
            require(not self._done and not self._end_hook_pending,
                    'End-hook diagnostic already reserved')
            require(not self._owner_off and
                    self.session.status()['next_print_armed'],
                    'Optional postprint diagnostic OFF')
            self._selected_live()
            require(self._printing_began and not self._cancelled and
                    self._poststart_event is None,
                    'Protected selected print/cancel/motor guards not satisfied')
            nonce=gcmd.get('TOKEN','')
            require(isinstance(nonce,str) and self._prepared is not None and
                    hmac.compare_digest(nonce,self._prepared['nonce']),
                    'Untrusted terminal marker nonce')
            self._end_hook_pending=True
            self._end_hook_nonce=nonce
            gcmd.respond_info('AutoXY postprint terminal marker verified; '
                'native RatOS END_PRINT will invoke guarded optical hook '
                'before its IDEX motor shutdown.')
        except Exception as exc:
            self._end_hook_pending=False
            self._end_hook_nonce=None
            try:gcmd.respond_info('AutoXY postprint NOT RUN: '+
                   str(exc)[:160]+'; original END_PRINT continues.')
            except Exception:pass
        return None

    def cmd_end_hook(self,gcmd):
        """RatOS native USER_END_PRINT_PARK hook, before unconditional M84."""
        if not self._end_hook_pending:
            return None
        start=self.reactor.monotonic()
        result=None
        try:
            require(not self._done and self._printing_began and
                    not self._cancelled and not self._owner_off and
                    self._end_hook_nonce is not None,
                    'No eligible end-of-print optical session')
            require(self._prepared is not None and
                    hmac.compare_digest(self._end_hook_nonce,
                                        self._prepared['nonce']),
                    'Postprint end-hook token invalid')
            self._selected_live()
            # Native END_PRINT has already set is_printing_gcode=False.
            # Recheck it at execution time rather than trusting G-code
            # file position or an earlier authenticated print marker.
            require(self.gate.sts('gcode_macro START_PRINT').get(
                        'is_printing_gcode') is False,
                    'Native END_PRINT nonprinting state not established')
            require(
                self._native_vaoc_active_print_qualified is True
                or self._owner_supervised_trial_eligible(),
                'Owner ACK=1 and exact loaded RatOS VAOC/END_PRINT sources '
                'required before supervised postprint motion')
            self._done=True
            self._terminal_nonce_verified=True
            report=self.gate.report
            require(isinstance(report,dict) and report.get('mode')=='PRINT'
                    and report.get('status') in (
                        'CALIBRATED_AND_VAOC_EXITED',
                        'MEASURE_ONLY_VERIFIED_AND_VAOC_EXITED'),
                    'Original protected preprint camera proof absent')
            self._start_report=dict(report)
            self._postprint_heaters_touched=False
            self._start_motor_signature=self.gate._motion_motor_signature()
            require(self._start_motor_signature is not None,
                    'Final-only measurement requires currently enabled motors')
            self._start_offsets=list(self.gate.offsets())
            self._start_epoch='final-%0.6f'%start
            self._in_measure=True
            self._final_watchdog()
            # Pre-marker RatOS homing is NOT being reclassified as safe drift;
            # the old preprint baseline is discarded. We observe the final
            # nozzle XY independently and explicitly report NO drift.
            thermal_proof=self._match_preprint_camera_temps(start)
            gcmd.respond_info(
                'AutoXY postprint nozzle temperatures matched and stable: '
                'T0 %.1f/%.1f C; T1 %.1f/%.1f C for %.0fs; '
                'camera tolerance +/-%.1f C.'%(
                    thermal_proof['actual_ready_c'][0],
                    thermal_proof['reference_actual_c'][0],
                    thermal_proof['actual_ready_c'][1],
                    thermal_proof['reference_actual_c'][1],
                    thermal_proof['stability_seconds'],
                    thermal_proof['band_c']))
            def observe(live_guard):
                remaining=self.max_end_seconds-(
                    self.reactor.monotonic()-start)
                require(remaining>=30.,'Final camera time budget exhausted')
                return execute_final_only_postprint_measurements(
                    self.gate,gcmd,live_guard,
                    max_seconds=min(300.,remaining))
            result=run_final_only_observation(
                live_evidence=self._final_live_evidence,
                watchdog=self._final_watchdog,
                observe=observe,
                monotonic=self.reactor.monotonic,
                budget_seconds=min(
                    300.,max(30.,self.max_end_seconds-(
                        self.reactor.monotonic()-start))))
            if result.get('status')!='NOT_RUN':
                pose_temps=_verify_matched_camera_thermal_result(
                    result,thermal_proof['reference_actual_c'],
                    thermal_proof['band_c'])
                result['thermal_comparison_qualified']=True
                result['postprint_nozzle_thermal_proof']={
                    'reference_actual_c':thermal_proof['reference_actual_c'],
                    'target_c':thermal_proof['target_c'],
                    'pose_sample_count':len(pose_temps),
                    'thermal_band_c':thermal_proof['band_c'],
                    'stable_seconds':thermal_proof['stability_seconds']}
                try:
                    result=attach_prepost_xy_comparison(
                        result,self._start_report,
                        reference_epoch_verified=(
                            self._startup_event is None
                            and self._poststart_event is None
                            and self.gate._reuse_motor_callbacks_ready is True))
                except Exception:
                    # A display-only comparison failure must never take
                    # ownership of RatOS END_PRINT or erase verified final XY.
                    logging.exception('AutoXY optional pre/post XY display error')
            if result.get('status')=='NOT_RUN':
                gcmd.respond_info(
                    'AutoXY postprint NOT RUN: '+
                    str(result.get('reason','No current camera proof'))[:190]+
                    '. Continuing ORIGINAL RatOS END_PRINT.')
            else:
                gcmd.respond_info(str(result.get(
                    'operator_visible_text','Final alignment result unavailable'))[:2600])
        except Exception as err:
            result={'status':'NOT_RUN','reason':str(err)[:220],
                    'measurement_type':'ABSOLUTE_FINAL_NOZZLE_XY',
                    'drift_since_print_start_mm':None,
                    'saved_offsets_modified':'UNVERIFIED_AFTER_FAILURE'}
            try:gcmd.respond_info('AutoXY postprint NOT RUN: '+str(err)[:150]
                    +'. Continuing ORIGINAL RatOS END_PRINT.')
            except Exception:pass
        finally:
            # Never leave our temporary postprint heater targets running.
            # RatOS native END_PRINT continues after this hook regardless of
            # any source failure; no saved offset or print flags are changed.
            if getattr(self,'_postprint_heaters_touched',False):
                try:
                    self.gcode.run_script_from_command('TURN_OFF_HEATERS')
                except Exception:
                    logging.exception(
                        'AutoXY postprint failed to switch off temporary '
                        'heater targets; native RatOS END_PRINT continues')
            self._postprint_heaters_touched=False
            self._in_measure=False
            self.session.off()
            self._prepared=None
            self._start_motor_signature=None
            self._start_offsets=None
            self._start_epoch=None
            self._start_report=None
            self._terminal_nonce_verified=False
            self._end_hook_pending=False
            self._end_hook_nonce=None
            if isinstance(result,dict):
                self._last_result=result
        return None

def load_config(config):
    return AutoXYPostprintRC16(config)
