#!/usr/bin/env python3
"""Read-only review of AutoXY no-write T0/T1 carriage endurance experiments.

Never sends G-code, requests Moonraker, touches nozzle offsets, or changes
printer files. Reads only the user's already generated local report.json.
Works on Python 3.9 (RatOS 2.1). For shared-Y V-Core 4 IDEX, report common
camera-relative Y separately from relative nozzle alignment in X/Y.
"""
import argparse
import json
import math
import os
from pathlib import Path
import stat

DEFAULT_ROOT=Path('/home/pi/auto_xy/print_gate_runs')
MAX_BYTES=12*1024*1024

def refused(why):
    raise ValueError('REFUSED: '+why)

def load(path):
    path=Path(path)
    if path.is_symlink() or not path.is_file():
        refused('report must be an actual regular file, not a symlink')
    st=path.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or st.st_size>MAX_BYTES:
        refused('report size or link count invalid')
    fd=os.open(str(path),os.O_RDONLY|getattr(os,'O_NOFOLLOW',0))
    with os.fdopen(fd,'rb') as f:
        old=os.fstat(f.fileno())
        raw=f.read(MAX_BYTES+1)
        new=os.fstat(f.fileno())
    if old.st_ino!=new.st_ino or old.st_mtime_ns!=new.st_mtime_ns:
        refused('report changed during read')
    if len(raw)>MAX_BYTES:
        refused('report too large')
    try:
        result=json.loads(raw)
    except (ValueError,UnicodeDecodeError):
        refused('report is not valid JSON')
    if not isinstance(result,dict):
        refused('report must be an object')
    return result

def find_latest(root):
    root=Path(root)
    if root.is_symlink() or not root.is_dir():
        refused('report directory missing or untrusted')
    options=[]
    for folder in root.iterdir():
        if folder.is_symlink() or not folder.is_dir():
            continue
        if not folder.name.endswith('_idle') and '_idle_' not in folder.name:
            continue
        path=folder/'report.json'
        if path.is_file() and not path.is_symlink():
            options.append(path)
    for path in sorted(options,key=lambda p:p.stat().st_mtime_ns,reverse=True):
        try:
            report=load(path)
        except ValueError:
            continue
        if (isinstance(report.get('endurance'),dict)
                and report['endurance'].get('no_offset_correction') is True):
            return path
    refused('no no-write endurance report exists; run the supervised test first')

def pair(v):
    if not isinstance(v,(tuple,list)) or len(v)!=2:
        refused('expected XY pair')
    if not all(type(x) in (int,float) and math.isfinite(x)
               and abs(x)<100 for x in v):
        refused('invalid or unbounded XY values')
    return [float(v[0]),float(v[1])]

def spans(rows):
    if not rows:return None
    out=[]
    for axis in (0,1):
        vals=[p[axis] for p in rows]
        out.append(round(max(vals)-min(vals),6))
    return out

def summarize(report):
    e=report.get('endurance')
    if not isinstance(e,dict) or e.get('no_offset_correction') is not True:
        refused('not an AutoXY no-offset-write repeatability report')
    if report.get('mode')!='IDLE' or report.get('operation_mode')!='ENDURANCE_NO_WRITE_REPEATABILITY':
        refused('this report is not the standalone no-write test')
    vs=report.get('endurance_visits')
    if not isinstance(vs,list) or len(vs)<2:
        refused('not enough accepted camera visits to compare')
    visit_counts=set();tool_positions={0:[],1:[]};t0_drift=[];t1_drift=[]
    relative=[];within=[];temperatures={0:[],1:[]};chambers=[]
    for n,item in enumerate(vs):
        if not isinstance(item,dict) or item.get('tool')!=n%2 or item.get('visit_index')!=n:
            refused('missing/reordered T0/T1 visit')
        if item.get('change_count')!=n or n in visit_counts:
            refused('tool-change ordering incomplete')
        visit_counts.add(n)
        images=item.get('images')
        if not isinstance(images,dict):
            refused('missing accepted image pair')
        points=[]
        for tag in ('A','B'):
            entry=images.get(tag)
            if not isinstance(entry,dict) or not entry.get('sha256') or not entry.get('path'):
                refused('missing camera evidence for visit')
            points.append(pair(entry.get('from_tool_baseline_mm')))
        tool_positions[n%2].extend(points)
        within.append(pair(item.get('b_minus_a_mm')))
        if item.get('relative_change_mm') is not None:
            if n%2!=1:refused('relative XY must belong to T1-after-T0 visit')
            relative.append(pair(item['relative_change_mm']))
        thermal=item.get('repeatability_thermal')
        if not isinstance(thermal,dict):
            refused('missing actual per-visit nozzle temperatures')
        actual=thermal.get('actual_c')
        if not (isinstance(actual,(list,tuple)) and len(actual)==2
                and all(type(x) in (int,float) and math.isfinite(x)
                        and 0<=x<=155 for x in actual)):
            refused('missing or implausible per-visit thermistor temperatures')
        for k in (0,1):
            if not (0<=actual[k]<=155):
                refused('implausible thermistor temperature')
            temperatures[k].append(actual[k])
        ch=item.get('chamber_air')
        if isinstance(ch,dict) and type(ch.get('actual_c')) in (float,int):
            val=float(ch['actual_c'])
            if math.isfinite(val) and -30<=val<=120:
                chambers.append(val)
    # Refuse any claim of no offset changes that isn't corroborated by
    # the existing source's saved original, pre-endurance, and final values.
    def xyz(value):
        if not (isinstance(value,(list,tuple)) and len(value)==3 and
                all(type(x) in (int,float) and math.isfinite(x)
                        for x in value)):
            refused('missing or invalid saved offset proof')
        return list(value)
    old=xyz(report.get('original_offsets'))
    at_endurance=xyz(e.get('start_offsets'))
    verified=xyz(report.get('endurance_calibration_offsets'))
    last=xyz(report.get('final_offsets'))
    if (max(abs(old[k]-other[k]) for k in (0,1,2)
            for other in (at_endurance,verified,last))>1e-6
            or report.get('corrections_applied',0)!=0):
        refused('saved offset mismatch or correction detected in no-write report')
    ref=e.get('initial_thermal_reference')
    if not isinstance(ref,dict) or not isinstance(ref.get('actual_c'),list):
        refused('original stabilized thermal reference missing')
    refs=ref['actual_c']
    if len(refs)!=2 or not all(type(a) in (int,float) and math.isfinite(a) for a in refs):
        refused('initial thermal reference invalid')
    # Existing stable camera band comes from the controller's actual value.
    # The test's original code enforces the band per visit; this analysis
    # checks the stored thermal range against its reference conservatively.
    band=float(report.get('thermal_stability_band_c',2.))
    if not math.isfinite(band) or not .5<=band<=5:
        band=2.
    matched=all(all(abs(v-refs[k])<=band for v in temperatures[k])
                for k in (0,1))
    result={
        'test':'RC16_NO_WRITE_X_CARRIAGE_REPEATABILITY',
        'status':report.get('status'),
        'toolchanges_recorded':len(vs)-1,
        'complete':e.get('status')=='COMPLETED' and
                   report.get('status')=='ENDURANCE_COMPLETE_AND_VAOC_EXITED',
        'saved_offset_corrections_applied_during_test':0,
        'T0_camera_relative_span_mm':spans(tool_positions[0]),
        'T1_camera_relative_span_mm':spans(tool_positions[1]),
        'T1_minus_T0_change_span_mm':spans(relative),
        'last_T1_minus_T0_change_mm':relative[-1] if relative else None,
        'within_visit_A_B_span_mm':spans(within),
        'T0_nozzle_actual_range_c':[round(min(temperatures[0]),2),round(max(temperatures[0]),2)],
        'T1_nozzle_actual_range_c':[round(min(temperatures[1]),2),round(max(temperatures[1]),2)],
        'temperatures_within_reference_band':matched,
        'chamber_air_range_c':[round(min(chambers),2),round(max(chambers),2)] if chambers else None,
        'shared_y_interpretation':'T0 and T1 share ONE physical Y gantry; common camera-frame Y shift is NOT two independent Y-carriage errors.',
        'offsets_modified':False,
        'printer_actions_sent':False,
        'conclusion':'Observed optical repeatability only; not independent proof of carriage mechanical drift or camera/gantry stationarity.'
    }
    return result

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    group=ap.add_mutually_exclusive_group(required=True)
    group.add_argument('--latest',action='store_true',
                       help='select most recent local no-write idle test report')
    group.add_argument('--report',type=Path,
                       help='specific private report.json path')
    ap.add_argument('--root',type=Path,default=DEFAULT_ROOT)
    args=ap.parse_args()
    try:
        path=find_latest(args.root) if args.latest else args.report
        out=summarize(load(path))
        print(json.dumps(out,indent=2,sort_keys=True))
        if not out['complete']:
            print('WARNING: partial/failed experiment; do not treat it as a completed test.')
        if not out['temperatures_within_reference_band']:
            print('WARNING: temperatures changed; do not infer mechanical drift.')
        return 0 if out['complete'] and out['temperatures_within_reference_band'] else 2
    except (OSError,ValueError,TypeError,KeyError,OverflowError) as e:
        print(json.dumps({'status':'REFUSED','reason':str(e),
                          'printer_actions_sent':False}))
        return 2

if __name__=='__main__':
    raise SystemExit(main())
