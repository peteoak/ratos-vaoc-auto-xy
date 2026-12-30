"""RC16 optional postprint FINAL-ONLY optical evidence policy (offline-only).

The owner wants the *final* T0/T1 nozzle XY alignment, not an unreliable
drift calculation against a before-homing camera baseline.  This module
does not trigger Klipper actions, move the toolhead, change nozzle offsets,
or permit a print start.  It is an independently testable acceptance gate
for a future adapted postprint camera controller.

The protected print-start calibration is NOT relaxed. A real home or
stepper disable after the signed model-start marker invalidates final
measurements. Earlier homing DOES invalidate the OLD preprint baseline,
but may not invalidate a new independent final-only observation if the
current machine is genuinely homed with all registered steppers active.
"""
from __future__ import annotations
import math
from collections.abc import Mapping

MAX_ABSOLUTE_MM=0.300
REPEATABILITY_MM=0.030
TOLERANCE_MM=0.030

class Refuse(ValueError):
    pass

def require(value,why):
    if not value:
        raise Refuse(why)

def _finite_pair(value):
    require(isinstance(value,(list,tuple)) and len(value)==2 and
            all(type(x) in (int,float) and math.isfinite(x) for x in value),
            'INVALID_XY_VECTOR')
    return tuple(float(x) for x in value)

def final_only_preflight(evidence):
    """Return FINAL_ONLY_ELIGIBLE or a precise fail-closed refusal.

    A separate authenticated selected-file/runtime watchdog MUST prove
    the evidence is live, not an untrusted G-code parameter. This routine
    has no authority to touch hardware and never authorizes printing.
    """
    require(isinstance(evidence,Mapping),'INVALID_EVIDENCE')
    expected={
        'opted_in','same_protected_file','inline_nonce_verified',
        'original_print_start_verified','model_start_marker_verified',
        'print_state','sd_active','native_vaoc_idle','xyz_homed',
        'all_motion_motors_enabled','motor_monitor_proven',
        'active_homing','motion_event_since_model_start',
        'cancel_requested','klipper_ready','camera_commissioned',
        'camera_temperature_safe','camera_vision_ready',
        'camera_transform_valid','same_saved_offsets',
        'clearance_acknowledged','report_is_print_start',
        'original_end_print_preserved'
    }
    require(set(evidence)==expected,'EVIDENCE_SCHEMA_MISMATCH')
    for field in expected-{'print_state','motion_event_since_model_start'}:
        require(type(evidence[field]) is bool,'NON_BOOLEAN_'+field.upper())
    require(evidence['print_state']=='printing','NO_ACTIVE_PRINT')
    require(evidence['sd_active'],'VIRTUAL_SD_NOT_ACTIVE')
    for field,reason in (
        ('opted_in','OPERATOR_NOT_OPTED_IN'),
        ('same_protected_file','PROTECTED_FILE_IDENTITY_LOST'),
        ('inline_nonce_verified','INLINE_TOKEN_UNTRUSTED'),
        ('original_print_start_verified','ORIGINAL_AUTOXY_GATE_NOT_VERIFIED'),
        ('model_start_marker_verified','MODEL_START_MARKER_NOT_VERIFIED'),
        ('native_vaoc_idle','VAOC_ALREADY_ACTIVE'),
        ('xyz_homed','CURRENT_XYZ_NOT_HOMED'),
        ('all_motion_motors_enabled','MOTION_MOTOR_DISABLED'),
        ('motor_monitor_proven','MOTOR_MONITOR_NOT_PROVEN'),
        ('klipper_ready','KLIPPER_NOT_READY'),
        ('camera_commissioned','CAMERA_NOT_COMMISSIONED'),
        ('camera_temperature_safe','NOZZLE_TEMPERATURE_UNSAFE'),
        ('camera_vision_ready','CAMERA_NOT_READY'),
        ('camera_transform_valid','CAMERA_TRANSFORM_UNVERIFIED'),
        ('same_saved_offsets','SAVED_OFFSETS_CHANGED'),
        ('clearance_acknowledged','OWNER_CLEARANCE_NOT_ACKNOWLEDGED'),
        ('report_is_print_start','NO_CURRENT_PRINT_AUTOXY_REPORT'),
        ('original_end_print_preserved','NATIVE_END_PRINT_NOT_PRESERVED')
    ):
        require(evidence[field],reason)
    require(not evidence['active_homing'],'HOMING_IN_PROGRESS')
    require(not evidence['cancel_requested'],'CANCELLATION_REQUESTED')
    require(evidence['motion_event_since_model_start'] is None,
            'MODEL_PRINT_MOTOR_OR_HOMING_EVENT')
    return {
        'status':'FINAL_ONLY_ELIGIBLE_FOR_SEPARATE_LIVE_WATCHDOG',
        'classification':'CURRENT_ABSOLUTE_XY_ONLY',
        'preprint_baseline_comparable':False,
        'postprint_motion_authorized':False,
        'printer_print_authorized':False,
        'saved_offsets_writable':False,
        'native_end_print_must_follow':True,
    }

def classify_final_only(readings,*,two_distinct_capture_sets,
                        camera_exit_verified,offsets_unchanged):
    """A purely numerical final-absolute XY report; never infer drift."""
    require(type(two_distinct_capture_sets) is bool and
            type(camera_exit_verified) is bool and
            type(offsets_unchanged) is bool,'INVALID_MEASUREMENT_ATTESTATION')
    require(two_distinct_capture_sets,'CAMERA_CAPTURES_NOT_INDEPENDENT')
    require(camera_exit_verified,'NATIVE_VAOC_EXIT_UNVERIFIED')
    require(offsets_unchanged,'SAVED_OFFSETS_NOT_PRESERVED')
    require(isinstance(readings,(tuple,list)) and len(readings)==2,
            'TWO_INDEPENDENT_READINGS_REQUIRED')
    a,b=(_finite_pair(x) for x in readings)
    discrepancy=tuple(b[i]-a[i] for i in range(2))
    mean=tuple((a[i]+b[i])/2. for i in range(2))
    if max(map(abs,discrepancy))>REPEATABILITY_MM:
        state='UNSTABLE'
    elif max(abs(x) for x in (a+b))>TOLERANCE_MM:
        state='FINAL_ALIGNMENT_OUT_OF_TOLERANCE'
    else:
        state='FINAL_ALIGNMENT_IN_TOLERANCE'
    return {
        'status':state,
        'measurement_type':'ABSOLUTE_FINAL_NOZZLE_XY',
        'final_xy_mm':list(mean),
        'readings_xy_mm':[list(a),list(b)],
        'repeat_delta_mm':list(discrepancy),
        'drift_since_print_start_mm':None,
        'preprint_baseline_comparable':False,
        'printer_print_authorized':False,
        'saved_offsets_modified':False,
        'native_end_print_must_follow':True,
    }
