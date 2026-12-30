#!/usr/bin/env python3
"""READ-ONLY actual RatOS native VAOC/END_PRINT macro audit.

No G-code, no movement, no restart, no file modifications, no offsets.
Only prints verified macro existence, hashes and risk categories. It never
prints complete user macro text or saved nozzle settings. It is not an
installer and does not authorize postprint camera motion.
"""
import hashlib
import json
import re
from urllib.request import urlopen

BASE='http://127.0.0.1:7125'
MAX_REPLY=4*1024*1024
NAMES=('_VAOC_START','_START_VAOC','_VAOC_END',
       '_VAOC_LOAD_TOOL','_VAOC_MOVE','END_PRINT')
PATTERNS={
 'home_command':r'\b(?:MAYBE_HOME|G28|RATOS_HOMING)\b',
 'start_print':r'\bSTART_PRINT\b',
 'motor_disable':r'\b(?:M84|M18|DISABLE_MOTORS)\b',
 'change_offset':r'\b(?:SET_GCODE_OFFSET|RESET_NAMED_OFFSET|SET_NAMED_OFFSET)\b',
 'save_gcode_state':r'\bSAVE_GCODE_STATE\b',
 'restore_gcode_state':r'\bRESTORE_GCODE_STATE\b',
 'idex_mode_change':r'\b(?:SET_DUAL_CARRIAGE|_IDEX_SINGLE|IDEX_SINGLE)\b',
 'move_or_select':r'\b(?:G0|G1|_SELECT_TOOL|_VAOC_LOAD_TOOL)\b',
 'filament_sensor_override':r'\bSET_FILAMENT_SENSOR\b',
 'print_phase_override':r'\bSET_GCODE_VARIABLE\s+MACRO=START_PRINT\b',
}
def get(path):
    with urlopen(BASE+path,timeout=10) as response:
        raw=response.read(MAX_REPLY+1)
    if not raw or len(raw)>MAX_REPLY:
        raise ValueError('Untrustworthy Moonraker response')
    return json.loads(raw)['result']

def main():
    info=get('/printer/info')
    state=get('/printer/objects/query?configfile&print_stats&virtual_sdcard')['status']
    config=state.get('configfile',{}).get('config',{})
    records={}
    for name in NAMES:
        item=config.get('gcode_macro '+name,{})
        code=item.get('gcode') if isinstance(item,dict) else None
        if not isinstance(code,str) or not code.strip():
            records[name]={'present':False}
            continue
        risks={key:bool(re.search(pat,code,re.I))
               for key,pat in PATTERNS.items()}
        records[name]={
            'present':True,
            'bytes':len(code.encode('utf8')),
            'sha256_prefix':hashlib.sha256(code.encode('utf8')).hexdigest()[:20],
            'risk':risks
        }
    starter=records.get('_START_VAOC',{})
    risk=starter.get('risk') or {}
    risky=any(risk.get(k,False) for k in (
         'home_command','start_print','change_offset','save_gcode_state',
         'idex_mode_change','move_or_select'))
    report={
        'tool':'AUTOXY_RC16_NATIVE_VAOC_PRINT_CONTEXT_AUDIT',
        'klipper_state':info.get('state'),
        'print_state':state.get('print_stats',{}).get('state'),
        'sd_active':state.get('virtual_sdcard',{}).get('is_active'),
        'native_vaoc_start_macro_assumed_safe_in_active_print':False,
        'native_macro_has_nonprinting_assumptions':bool(risky),
        'active_print_optical_motion_authorized':False,
        'printer_actions_sent':False,
        'files_or_offsets_modified':False,
        'macros':records,
        'next_action':'REVIEW_NATIVE_VAOC_MACRO_AND_NONPRINTING_CONSTRAINTS'
    }
    print(json.dumps(report,indent=2,sort_keys=True))

if __name__=='__main__':
    try:main()
    except Exception as exc:
        print(json.dumps({'tool':'AUTOXY_RC16_NATIVE_VAOC_PRINT_CONTEXT_AUDIT',
          'status':'READ_ONLY_AUDIT_REFUSED',
          'reason_type':type(exc).__name__,
          'printer_actions_sent':False},indent=2))
        raise SystemExit(2)
