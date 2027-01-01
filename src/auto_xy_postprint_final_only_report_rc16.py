"""RC16 final-only optical classification, two independent camera evidence pairs.

Offline-only pure report handling.  No G-code, Klipper registration, motion,
printing authority or offset writes. Can be called only AFTER separately
authenticated live observer returns a complete verified camera result.
"""
import math
from collections.abc import Mapping
try:
    from auto_xy_postprint_final_only_policy_rc16 import (
        Refuse,require,classify_final_only)
except ImportError:
    from .auto_xy_postprint_final_only_policy_rc16 import (
        Refuse,require,classify_final_only)

def digest(s):
    require(type(s) is str and len(s)==64 and
            all(c in '0123456789abcdef' for c in s),'INVALID_CAMERA_SHA256')
    return s

def final_only_report(observation):
    require(isinstance(observation,Mapping),'INVALID_FINAL_CAMERA_OBSERVATION')
    require(observation.get('status')=='OBSERVED_FINAL_ONLY',
            'FINAL_ONLY_CAMERA_NOT_OBSERVED')
    require(observation.get('measurement_type')=='ABSOLUTE_FINAL_NOZZLE_XY'
            and observation.get('preprint_baseline_comparable') is False
            and observation.get('drift_since_print_start_mm') is None,
            'UNTRUSTED_OLD_BASELINE_CLAIM')
    require(observation.get('offsets_modified') is False and
            observation.get('commissioning_modified') is False,
            'OFFSETS_OR_COMMISSIONING_NOT_PRESERVED')
    evidence=observation.get('camera_capture_evidence')
    require(isinstance(evidence,(tuple,list)) and len(evidence)==2,
            'TWO_INDEPENDENT_CAPTURE_SETS_REQUIRED')
    hashes=[]
    timestamps=[]
    for pair in evidence:
        require(isinstance(pair,Mapping) and
                set(pair)=={'t0_sha256','t1_sha256',
                            'completed_monotonic_s'},
                'INVALID_CAMERA_PROVENANCE')
        hashes.extend((digest(pair['t0_sha256']),digest(pair['t1_sha256'])))
        tm=pair['completed_monotonic_s']
        require(type(tm) in (int,float) and math.isfinite(tm) and tm>=0,
                'INVALID_CAMERA_TIME')
        timestamps.append(float(tm))
    require(len(set(hashes))==4,'REUSED_CAMERA_IMAGE')
    require(.25<=timestamps[1]-timestamps[0]<=120.,
            'UNTRUSTWORTHY_CAPTURE_TIMING')
    require(observation.get('capture_count')==12,
            'INCOMPLETE_T0_T1_T0_CAMERA_CAPTURES')
    require(observation.get('native_vaoc_exit_verified') is True,
            'NATIVE_VAOC_EXIT_UNVERIFIED')
    result=classify_final_only(
        observation.get('readings_xy_mm'),
        two_distinct_capture_sets=True,camera_exit_verified=True,
        offsets_unchanged=True)
    result['camera_capture_sha256']=[
        {'t0_sha256':evidence[i]['t0_sha256'],
         't1_sha256':evidence[i]['t1_sha256']} for i in range(2)]
    # Pixel positions are separately verified camera-frame locations, not
    # nozzle machine coordinates. Optional enrichment must never be
    # fabricated from the signed G-code, offsets or the final error alone.
    centres=observation.get('camera_tool_centres_px')
    if centres is not None:
        require(isinstance(centres,(list,tuple)) and len(centres)==2,
                'INVALID_POSTPRINT_CAMERA_CENTRE_SETS')
        positions=[]
        for row in centres:
            require(isinstance(row,Mapping) and
                    set(row)=={'t0_start_px','t1_px','t0_return_px'},
                    'INVALID_POSTPRINT_CAMERA_CENTRE_LABELS')
            def point(name):
                value=row[name]
                require(isinstance(value,(list,tuple)) and len(value)==2
                        and all(type(x) in (int,float) and math.isfinite(x)
                                for x in value),
                        'INVALID_POSTPRINT_CAMERA_CENTRE')
                return [float(x) for x in value]
            first,second,returned=(point('t0_start_px'),
                                   point('t1_px'),point('t0_return_px'))
            positions.append({
                't0_px':[(first[i]+returned[i])/2. for i in range(2)],
                't1_px':second,
            })
        result['postprint_tool_centres_px']={
            't0_px':[(positions[0]['t0_px'][i]+positions[1]['t0_px'][i])/2.
                     for i in range(2)],
            't1_px':[(positions[0]['t1_px'][i]+positions[1]['t1_px'][i])/2.
                     for i in range(2)],
            'coordinate_frame':'STATIONARY_CAMERA_PIXELS',
            'independent_measurements':2,
        }
    # Optional sensor telemetry was recorded at the ALREADY verified camera
    # poses. Treat it as reporting data only; never change optical acceptance
    # or fault because a printer/controller did not supply telemetry.
    samples=observation.get('postprint_camera_pose_temperature_samples_c')
    if isinstance(samples,(list,tuple)) and len(samples)==2:
        result['postprint_camera_pose_temperature_samples_c']=samples
    result['postprint_physical_observation_verified']=False
    result['operator_visible_text']=(
        'AutoXY postprint '+result['status']+
        ' final XY X=%+.5f Y=%+.5f mm (independent final only; '
        'NOT pre-to-post drift). Normal RatOS END_PRINT follows.'%
        tuple(result['final_xy_mm']))
    return result
