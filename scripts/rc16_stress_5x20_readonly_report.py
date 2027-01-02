#!/usr/bin/env python3
"""Read-only six-checkpoint IDEX simulated-print camera report summary.

Does not connect to printer, send G-code, alter image data or change offsets.
Python 3.9 compatible, safe for owner-local AutoXY JSON reports.
"""
import argparse
import json
import math
from pathlib import Path
import stat

ROOT=Path('/home/pi/auto_xy/print_gate_runs')

def read_report(path):
    p=Path(path)
    if p.is_symlink() or not p.is_file():
        raise ValueError('Missing/untrusted stress report')
    st=p.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or st.st_size>5*1024*1024:
        raise ValueError('Invalid report file size/link count')
    with p.open('rb') as stream:
        raw=stream.read(5*1024*1024+1)
    if len(raw)>5*1024*1024:
        raise ValueError('Report exceeds read-only diagnostic cap')
    data=json.loads(raw)
    if not isinstance(data,dict):
        raise ValueError('Not a JSON object')
    return data

def numeric_pair(value):
    if not isinstance(value,(list,tuple)) or len(value)!=2:
        raise ValueError('Invalid XY pair')
    if any(type(x) not in (float,int) or not math.isfinite(x)
           or abs(x)>20 for x in value):
        raise ValueError('Out-of-bounds/non-finite XY measurement')
    return [float(v) for v in value]

def summarize(report):
    rows=report.get('checkpoints',[])
    groups=report.get('cycles',[])
    if (report.get('mode')!='IDLE_SIMULATED_PRINT'
            or report.get('print_authorized') is not False
            or report.get('stored_offsets_writes_authorized') is not False):
        raise ValueError('Not the authenticated standalone diagnostic schema')
    if not isinstance(rows,list) or not isinstance(groups,list):
        raise ValueError('Malformed checkpoint/cycle collection')
    if len(rows)>6 or len(groups)>5:
        raise ValueError('Unexpected checkpoint/cycle count')
    report_complete=(report.get('status')=='COMPLETE')
    if report_complete:
        if len(rows)!=6 or len(groups)!=5 or not all(
                x.get('toolchanges')==20 and x.get('T0_lines')==95
                and x.get('T1_lines')==95 for x in groups):
            raise ValueError('Incomplete or invalid 5x20 completed run')
        if report.get('original_offsets_still_equal') is not True:
            raise ValueError('No valid original-offset equality proof')
    results=[]
    for i,item in enumerate(rows):
        if not isinstance(item,dict) or item.get('index')!=i:
            raise ValueError('Checkpoint order is not 0 to 5')
        first=numeric_pair(item['initial_t1_minus_t0_mm'])
        current=numeric_pair(item['relative_t1_minus_t0_mm'])
        change=numeric_pair(item['relative_change_from_start_mm'])
        t0=numeric_pair(item['t0_position_from_initial_t0_mm'])
        t1=numeric_pair(item['t1_position_from_initial_t0_mm'])
        if max(abs(current[k]-first[k]-change[k]) for k in (0,1))>.00005:
            raise ValueError('Inconsistent camera relative offset evidence')
        temps=item.get('temperature_samples',[])
        if not isinstance(temps,list) or len(temps)!=3:
            raise ValueError('Missing 3-pose thermal evidence')
        thermal=temps[1]
        actual=thermal.get('actual_c')
        if not isinstance(actual,(list,tuple)) or len(actual)!=2 or not all(
                type(v) in (float,int) and 100<=v<=155 for v in actual):
            raise ValueError('Unqualified T0/T1 camera temperatures')
        air=thermal.get('chamber_actual_c')
        air=round(float(air),2) if type(air) in (float,int) and math.isfinite(air) else None
        results.append({
            'checkpoint':i,
            'toolchanges_total':i*20,
            'T0_from_initial_mm':t0,
            'T1_from_initial_mm':t1,
            'T1_minus_T0_mm':current,
            'relative_change_from_initial_mm':change,
            'within_XY_0p030mm':max(abs(v) for v in current)<=.030,
            'T0_temp_C':round(float(actual[0]),2),
            'T1_temp_C':round(float(actual[1]),2),
            'chamber_air_C':air,
            'elapsed_s':round(float(item.get('elapsed_from_initial_camera_s',0.)),1),
        })
    return {
        'status':'COMPLETE' if report_complete else 'PARTIAL_OR_FAILED',
        'checkpoints_validated':len(results),
        'toolchanges_recorded':sum(int(x.get('toolchanges',0)) for x in groups),
        'saved_offsets_equal':report.get('original_offsets_still_equal'),
        'single_shared_Y_gantry':True,
        'XY_nozzle_offsets_ever_corrected':False,
        'table':results,
        'interpretation':'Compare independent X carriage changes and relative T1-T0 alignment. T0 and T1 share ONE Y gantry: common Y camera shift is not two separate Y mechanical drifts. Matching hotend thermistors alone cannot prove complete thermal equilibrium.',
        'printer_commands_sent':False,
        'files_modified':False,
    }

def latest(root):
    root=Path(root)
    if not root.is_dir() or root.is_symlink():
        raise ValueError('Untrusted print diagnostic directory')
    paths=[p for p in root.glob('*_simstress/simulation.json')
           if p.is_file() and not p.is_symlink()
           and not p.parent.is_symlink()]
    if not paths:
        raise ValueError('No completed or partial stress experiment exists')
    return max(paths,key=lambda p:p.stat().st_mtime_ns)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--latest',action='store_true')
    group.add_argument('--report',type=Path)
    args=parser.parse_args()
    try:
        path=latest(ROOT) if args.latest else args.report
        print(json.dumps(summarize(read_report(path)),indent=2))
        return 0
    except (OSError,ValueError,KeyError,TypeError,OverflowError) as exc:
        print(json.dumps({'status':'REFUSED','reason':str(exc)[:200],
                          'printer_commands_sent':False}))
        return 2

if __name__=='__main__':
    raise SystemExit(main())
