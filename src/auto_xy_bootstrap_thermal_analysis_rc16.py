#!/usr/bin/env python3
"""Read-only OFFLINE cold/hot camera-relative displacement analysis.

Given two fresh four-pose homing/image sequences per temperature plateau,
compare their already validated mean camera centres. Optionally combine T0
and T1 to separate common image shift from differential tool motion. This
DOES NOT identify thermal expansion or bad homing as a cause: a camera mount
shift, changed nozzle, tool geometry or a wrong moving feature can explain
the same image displacement.

All inputs remain untrusted operator declarations; not physical Klipper
motor/homing/temperature receipts. NEVER authorizes a print, changes offsets,
commissioning, or the 96-pixel initial detection guard.
"""
import json
import math
from pathlib import Path
from auto_xy_bootstrap_repeat_homing_rc16 import (
    compare_two_rehomed_manifests, EvidenceRefused,
    MAX_BED_TEMP_DIFFERENCE_C, MAX_NOZZLE_TEMP_DIFFERENCE_C,
)

MIN_DIAGNOSTIC_BED_DELTA_C = 10.0
MIN_DIAGNOSTIC_NOZZLE_DELTA_C = 25.0
COMMISSIONED_INITIAL_WINDOW_PX = 96.0
COMMON_SHIFT_DIFFERENCE_PX = 12.0
ACROSS_PLATEAU_AXIS_VECTOR_ALERT_PX = 12.0


def require(ok, message):
    if not ok:
        raise EvidenceRefused(message)


def _vec(values, name):
    require(isinstance(values, list) and len(values)==2
            and all(type(x) in (int,float) and math.isfinite(x) for x in values),
            'Bad '+name)
    return [float(x) for x in values]


def _sub(a,b):
    return [a[0]-b[0],a[1]-b[1]]


def _mean(a,b):
    return [(a[i]+b[i])/2 for i in range(2)]


def _norm(a):
    return math.hypot(*a)


def _round(v):
    return [round(x,3) for x in v]


def _temperatures_from_files(paths):
    values=[]
    for path in paths:
        row=json.loads(Path(path).read_text(encoding='utf-8'))
        v=row.get('temperatures_c')
        require(isinstance(v,dict) and set(v)=={'bed','t0','t1'},
                'Missing complete declared temperature records')
        for key in ('bed','t0','t1'):
            require(type(v[key]) in (float,int) and math.isfinite(v[key])
                    and 0 <= v[key] <= (125 if key=='bed' else 350),
                    'Invalid declared temperature')
        values.append({k:float(v[k]) for k in ('bed','t0','t1')})
    return {key:sum(x[key] for x in values)/len(values)
            for key in ('bed','t0','t1')}


def _analyze_tool(label, paths, *, compare):
    require(isinstance(paths,dict)
            and set(paths)=={'cold_a','cold_b','hot_a','hot_b'},
            'Require exactly cold/hot A/B four-pose runs for '+label)
    filepaths=[Path(paths[x]).resolve() for x in ('cold_a','cold_b','hot_a','hot_b')]
    require(len(set(filepaths))==4,
            'Reused cold/hot replay manifests for '+label)
    cold=compare(filepaths[0],filepaths[1])
    hot=compare(filepaths[2],filepaths[3])
    require(cold.get('status')=='PROVISIONAL_REPEATABLE_IMAGE_SHIFT_NEEDS_REAL_HOMING_EVIDENCE'
            and hot.get('status')=='PROVISIONAL_REPEATABLE_IMAGE_SHIFT_NEEDS_REAL_HOMING_EVIDENCE'
            and cold.get('tool')==hot.get('tool')
            and cold.get('tool') in (0,1),
            'Both plateaus require repeatable same-tool image movement')
    tool=int(label[-1])
    require(cold['tool']==tool,'Incorrect tool/plateau input')
    require(cold.get('printer_print_authorized') is False
            and hot.get('printer_print_authorized') is False
            and cold.get('saved_offsets_modified') is False
            and hot.get('saved_offsets_modified') is False
            and cold.get('commissioning_modified') is False
            and hot.get('commissioning_modified') is False,
            'Potentially unsafe previous proof; refusing analysis')
    require(cold.get('camera_id')==hot.get('camera_id')
            and isinstance(cold.get('camera_id'),str),
            'Camera identity changed between temperature plateaus')
    ctemps=_temperatures_from_files(filepaths[:2])
    htemps=_temperatures_from_files(filepaths[2:])
    delta={k:round(htemps[k]-ctemps[k],3) for k in ('bed','t0','t1')}
    require(abs(delta['bed'])>=MIN_DIAGNOSTIC_BED_DELTA_C
            or abs(delta['t'+str(tool)])>=MIN_DIAGNOSTIC_NOZZLE_DELTA_C,
            'No meaningful declared temperature change for cold/hot comparison')
    allhash=cold.get('image_sha256_list',[])+hot.get('image_sha256_list',[])
    require(len(allhash)==16 and len(set(allhash))==16
            and all(isinstance(x,str) and x for x in allhash),
            'Reused image evidence between home/temperature plateaus')
    sessions=cold.get('source_session_ids',[])+hot.get('source_session_ids',[])
    epochs=cold.get('declared_homing_epochs',[])+hot.get('declared_homing_epochs',[])
    require(len(sessions)==len(set(sessions))==4
            and len(epochs)==len(set(epochs))==4,
            'Reused declared homing/session identity across plateaus')
    centre_c=_vec(cold.get('mean_reference_center_px'),'cold centre')
    centre_h=_vec(hot.get('mean_reference_center_px'),'hot centre')
    x_c=_vec(cold.get('mean_x_displacement_px'),'cold X vector')
    x_h=_vec(hot.get('mean_x_displacement_px'),'hot X vector')
    y_c=_vec(cold.get('mean_y_displacement_px'),'cold Y vector')
    y_h=_vec(hot.get('mean_y_displacement_px'),'hot Y vector')
    vector_change={'x':round(_norm(_sub(x_h,x_c)),3),
                   'y':round(_norm(_sub(y_h,y_c)),3)}
    shift=_sub(centre_h,centre_c)
    return {
        'tool':tool,
        'camera_id':cold['camera_id'],
        'cold_mean_center_px':_round(centre_c),
        'hot_mean_center_px':_round(centre_h),
        'camera_relative_cold_to_hot_shift_px':_round(shift),
        'shift_magnitude_px':round(_norm(shift),3),
        'shift_exceeds_original_96px_window':_norm(shift)>COMMISSIONED_INITIAL_WINDOW_PX,
        'observed_axis_vector_change_px':vector_change,
        'axis_scale_direction_changed':max(vector_change.values())>ACROSS_PLATEAU_AXIS_VECTOR_ALERT_PX,
        'declared_temperature_delta_c':delta,
        'declared_cold_temperatures_c':{k:round(v,2) for k,v in ctemps.items()},
        'declared_hot_temperatures_c':{k:round(v,2) for k,v in htemps.items()},
        'source_home_count':4,
        'distinct_image_count':16,
        'images_sha256_list':allhash,
        'source_session_ids':sessions,
        'declared_homing_epochs':epochs,
    }


def compare_thermal_plateaus(*, t0, t1=None,
                             compare=compare_two_rehomed_manifests):
    """Analyse two or four repeated-home pairs. NEVER make a print decision.

    t0/t1 mapping: cold_a, cold_b, hot_a, hot_b => private replay.json paths.
    The result reports observations, not causal hardware diagnoses.
    """
    require(t0 is not None,'T0 two-temperature evidence required')
    groups={'t0':t0}
    if t1 is not None:
        groups['t1']=t1
    result={}
    used_files=set()
    used_hashes=set()
    sessions=set()
    epochs=set()
    for name, paths in groups.items():
        require(isinstance(paths,dict),'Invalid tool evidence input')
        thisfiles={str(Path(x).resolve()) for x in paths.values()}
        require(not used_files.intersection(thisfiles),
                'Same replay manifest used for multiple tools')
        used_files.update(thisfiles)
        item=_analyze_tool(name,paths,compare=compare)
        result[name]=item
        hashes=set(item['images_sha256_list'])
        require(not used_hashes.intersection(hashes),
                'Same camera image reused between T0/T1 thermal trials')
        used_hashes.update(hashes)
        require(not sessions.intersection(item['source_session_ids'])
                and not epochs.intersection(item['declared_homing_epochs']),
                'Same declared session/homing epochs reused between tools')
        sessions.update(item['source_session_ids'])
        epochs.update(item['declared_homing_epochs'])
    if 't1' in result:
        a,b=result['t0'],result['t1']
        require(a['camera_id']==b['camera_id'],
                'T0 and T1 images do not declare the same fixed camera')
        for key in ('bed','t0','t1'):
            for suffix in ('cold','hot'):
                k=suffix+'_mean'
                v1=a['declared_'+suffix+'_temperatures_c'][key]
                v2=b['declared_'+suffix+'_temperatures_c'][key]
                limit=(MAX_BED_TEMP_DIFFERENCE_C if key=='bed'
                       else MAX_NOZZLE_TEMP_DIFFERENCE_C)
                require(abs(v1-v2)<=limit,
                        'T0/T1 images belong to inconsistent thermal plateaus')
        delta_a=a['camera_relative_cold_to_hot_shift_px']
        delta_b=b['camera_relative_cold_to_hot_shift_px']
        difference=_sub(delta_b,delta_a)
        differential=_norm(difference)
        common=_mean(delta_a,delta_b)
        relation={
            'common_camera_relative_shift_px':_round(common),
            'differential_tool_shift_px':_round(difference),
            'differential_shift_magnitude_px':round(differential,3),
            'observed_shift_pattern':(
                'SIMILAR_TWO_TOOL_IMAGE_SHIFT' if differential<=COMMON_SHIFT_DIFFERENCE_PX
                else 'DIFFERENT_TWO_TOOL_IMAGE_SHIFT'),
            'important':'Similar image movement cannot identify thermal expansion vs camera motion/homing.',
        }
    else:
        relation={'observed_shift_pattern':'ONE_TOOL_ONLY_CAUSE_INDETERMINATE',
                  'important':'Without T1, common vs differential tool motion cannot be assessed.'}
    for item in result.values():
        item.pop('images_sha256_list',None)  # do not expose full private image identifiers
    return {
        'status':'OBSERVATIONAL_OFFLINE_TEMPERATURE_DISPLACEMENT_ONLY',
        'tools':result,
        'relationship':relation,
        'printer_print_authorized':False,
        'saved_offsets_modified':False,
        'commissioning_modified':False,
        'physically_verified_homing':False,
        'causal_hardware_diagnosis':'UNDETERMINED',
        'initial_96px_commissioned_guard_changed':False,
        'action':'Review actual Klipper pose/motor/home receipts; DO_NOT_PRINT based on this report.',
    }
