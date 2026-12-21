#!/usr/bin/env python3
"""Advisory-only repeated-home comparison for RC16 nozzle bootstrap images.

Compare TWO independently captured four-pose sets at nearly identical declared
temperatures. This is a diagnostic hypothesis, NOT hardware proof: operator
manifests cannot certify that physical homing or motor state was valid.
NEVER use the result to authorize a print, update offsets or commissioning.
"""
import math
from pathlib import Path
import re

from auto_xy_bootstrap_image_evidence_rc16 import (
    LABELS, load_manifest, replay_from_file,
    EvidenceRefused,
)

MAX_REFERENCE_SHIFT_BETWEEN_HOMES_PX = 8.0
MAX_AXIS_VECTOR_DIFFERENCE_PX = 12.0
MAX_BED_TEMP_DIFFERENCE_C = 2.0
MAX_NOZZLE_TEMP_DIFFERENCE_C = 5.0
TOKEN = re.compile(r'^[A-Za-z0-9_-]{8,100}$')


def require(ok, why):
    if not ok:
        raise EvidenceRefused(why)


def _temperatures(manifest):
    raw=manifest.get('temperatures_c')
    require(isinstance(raw,dict) and set(raw)=={'bed','t0','t1'},
            'Both runs require complete declared thermal evidence')
    out={}
    for key,upper in (('bed',125.),('t0',350.),('t1',350.)):
        value=raw[key]
        require(type(value) in (int,float) and math.isfinite(value)
                and 0 <= value <= upper,
                'Invalid declared '+key+' temperature')
        out[key]=float(value)
    return out


def _norm(point):
    return math.hypot(*point)


def _difference(a,b):
    require(isinstance(a,list) and isinstance(b,list)
            and len(a)==len(b)==2,
            'Missing signed image-movement vector')
    result=[]
    for x,y in zip(a,b):
        require(type(x) in (int,float) and type(y) in (int,float)
                and math.isfinite(x) and math.isfinite(y),
                'Invalid signed image-movement vector')
        result.append(float(x)-float(y))
    return _norm(result)


def compare_two_rehomed_manifests(first_path, second_path,
                                  *, replay=replay_from_file):
    """Offline double-home repeatability advisory, NO print authorization."""
    first_path=Path(first_path)
    second_path=Path(second_path)
    require(first_path.resolve()!=second_path.resolve(),
            'Two distinct private replay manifests are required')
    centre_a,radius_a,frames_a,tool_a=load_manifest(first_path)
    centre_b,radius_b,frames_b,tool_b=load_manifest(second_path)
    require(tool_a==tool_b and centre_a==centre_b and radius_a==radius_b,
            'Commissioned profile or tool changed between home captures')
    import json
    json_a=json.loads(first_path.read_text(encoding='utf-8'))
    json_b=json.loads(second_path.read_text(encoding='utf-8'))
    for field in ('session_id','homing_epoch'):
        require(json_a.get(field)!=json_b.get(field),
                'Same '+field+' used: cannot establish repeated-home independence')
    require(json_a.get('camera_id')==json_b.get('camera_id')
            and isinstance(json_a.get('camera_id'),str)
            and TOKEN.fullmatch(json_a['camera_id']),
            'Missing/mismatched camera declaration')
    t_a=_temperatures(json_a)
    t_b=_temperatures(json_b)
    for field,bound in (('bed',MAX_BED_TEMP_DIFFERENCE_C),
                        ('t0',MAX_NOZZLE_TEMP_DIFFERENCE_C),
                        ('t1',MAX_NOZZLE_TEMP_DIFFERENCE_C)):
        require(abs(t_a[field]-t_b[field])<=bound,
                'Temperature plateau changed between homes; separately compare cold and hot runs')
    a=replay(first_path)
    b=replay(second_path)
    require(a.get('tool')==tool_a and b.get('tool')==tool_b,
            'Replay tool mismatch')
    require(a.get('motion_correspondence')=='PROVISIONAL_UNTRUSTED_POSES'
            and b.get('motion_correspondence')=='PROVISIONAL_UNTRUSTED_POSES',
            'Four-image geometry was not provisionally established for BOTH homes')
    require(a.get('printer_print_authorized') is False
            and b.get('printer_print_authorized') is False
            and a.get('saved_offsets_modified') is False
            and b.get('saved_offsets_modified') is False
            and a.get('commissioning_modified') is False
            and b.get('commissioning_modified') is False,
            'Unexpected replay authorization/offset state')
    images_a=a.get('images',{})
    images_b=b.get('images',{})
    require(set(images_a)==set(LABELS) and set(images_b)==set(LABELS),
            'Missing full image provenance')
    hashes_a={images_a[k].get('image_sha256') for k in LABELS}
    hashes_b={images_b[k].get('image_sha256') for k in LABELS}
    require(None not in hashes_a and None not in hashes_b
            and len(hashes_a)==len(hashes_b)==4
            and not hashes_a.intersection(hashes_b),
            'Both rehome captures must use eight distinct camera image files')
    require(all(images_a[k].get('camera_frame_shape')==
                images_b[k].get('camera_frame_shape') for k in LABELS),
            'Camera resolution/view changed between homes')
    pa=a['provisional_match']
    pb=b['provisional_match']
    require(pa.get('action')=='SUPERVISED_REVIEW_ONLY_DO_NOT_PRINT'
            and pb.get('action')=='SUPERVISED_REVIEW_ONLY_DO_NOT_PRINT',
            'Unexpected provisional motion proof')
    reference_error=_difference(pa.get('reference_center_px'),
                                pb.get('reference_center_px'))
    x_error=_difference(pa.get('x_displacement_px'),
                        pb.get('x_displacement_px'))
    y_error=_difference(pa.get('y_displacement_px'),
                        pb.get('y_displacement_px'))
    require(reference_error<=MAX_REFERENCE_SHIFT_BETWEEN_HOMES_PX,
            'Position NOT repeatable across two declared homing events')
    require(max(x_error,y_error)<=MAX_AXIS_VECTOR_DIFFERENCE_PX,
            'Camera motion vectors NOT repeatable across two homing events')
    def _mean_pair(key):
        av=pa[key]; bv=pb[key]
        return [round((float(av[i])+float(bv[i]))/2, 3) for i in (0,1)]
    return {
        'status':'PROVISIONAL_REPEATABLE_IMAGE_SHIFT_NEEDS_REAL_HOMING_EVIDENCE',
        'mean_reference_center_px':_mean_pair('reference_center_px'),
        'mean_x_displacement_px':_mean_pair('x_displacement_px'),
        'mean_y_displacement_px':_mean_pair('y_displacement_px'),
        'camera_id':json_a['camera_id'],
        'image_sha256_list':sorted(hashes_a | hashes_b),
        'source_session_ids':[json_a['session_id'],json_b['session_id']],
        'tool':tool_a,
        'reference_spread_between_homes_px':round(reference_error,3),
        'x_vector_difference_px':round(x_error,3),
        'y_vector_difference_px':round(y_error,3),
        'temperature_differences_c':{
            k:round(abs(t_a[k]-t_b[k]),3) for k in ('bed','t0','t1')},
        'declared_homing_epochs':[json_a['homing_epoch'],json_b['homing_epoch']],
        'operator_declared_epochs_are_not_hardware_proof':True,
        'printer_print_authorized':False,
        'saved_offsets_modified':False,
        'commissioning_modified':False,
        'next':'Supervised endstop/motor/pose validation required before live integration.',
    }
