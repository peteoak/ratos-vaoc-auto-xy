"""RC16 postprint VAOC macro compatibility audit: READ ONLY.

RatOS 2.1 native VAOC assumes it starts outside printing: _START_VAOC may
invoke MAYBE_HOME, clear named/G-code offsets, change tool/IDEX state and
save a G-code state. These operations are NOT authorized during an active
protected print merely because the terminal marker is authenticated.

This module intentionally has NO command generation/motion authorization.
"""
import hashlib
import re
from collections.abc import Mapping

RISK={
    'can_rehome':r'\b(?:MAYBE_HOME|G28|RATOS_HOMING)\b',
    'can_start_print':r'\bSTART_PRINT\b',
    'can_disable_motors':r'\b(?:M84|M18|DISABLE_MOTORS)\b',
    'changes_offsets':r'\b(?:SET_GCODE_OFFSET|RESET_NAMED_OFFSET|SET_NAMED_OFFSET)\b',
    'saves_gcode_state':r'\bSAVE_GCODE_STATE\b',
    'restores_gcode_state':r'\bRESTORE_GCODE_STATE\b',
    'changes_idex_mode':r'\b(?:SET_DUAL_CARRIAGE|_IDEX_SINGLE|IDEX_SINGLE)\b',
    'moves_toolheads':r'\b(?:G0|G1|_SELECT_TOOL|_VAOC_LOAD_TOOL)\b',
    'changes_filament_sensors':r'\bSET_FILAMENT_SENSOR\b',
    'changes_print_phase':r'\bSET_GCODE_VARIABLE\s+MACRO=START_PRINT\b'
}
REQUIRED=('_VAOC_START','_START_VAOC','_VAOC_END','_VAOC_LOAD_TOOL','_VAOC_MOVE')
ALLOWED=tuple('gcode_macro '+name for name in REQUIRED)

def classify_active_macros(config):
    """Return bounded auditable evidence; no G-code body/private settings."""
    if not isinstance(config,Mapping):raise ValueError('Invalid live config')
    records={}
    for key,name in zip(ALLOWED,REQUIRED):
        item=config.get(key,{})
        gcode=item.get('gcode') if isinstance(item,Mapping) else None
        if not isinstance(gcode,str) or not gcode:
            records[name]={'present':False,'sha256':None,'risk':None}
            continue
        # Jinja and plain macro G-code are source text, not trusted commands.
        risks={label:bool(re.search(pattern,gcode,re.I))
               for label,pattern in RISK.items()}
        records[name]={
            'present':True,
            'bytes':len(gcode.encode('utf8')),
            'sha256':hashlib.sha256(gcode.encode('utf8')).hexdigest(),
            'risk':risks}
    entry=records['_VAOC_START']
    setup=records['_START_VAOC']
    end=records['_VAOC_END']
    unsafe=(
        not all(row['present'] for row in records.values())
        or any(setup['risk'].get(k,False) for k in (
            'can_rehome','changes_offsets','saves_gcode_state',
            'changes_idex_mode','moves_toolheads','changes_print_phase'))
        if setup['risk'] is not None else True
    )
    return {
        'tool':'AUTOXY_RC16_POSTPRINT_NATIVE_VAOC_READ_ONLY_REVIEW',
        'all_required_macros_present':all(
            row['present'] for row in records.values()),
        'native_vaoc_assumed_safe_during_active_print':False,
        'native_vaoc_used_during_active_protected_print':False,
        'active_print_camera_motion_authorized':False,
        'unsafe_native_start_behaviour_detected':bool(unsafe),
        'risk_source':'exact loaded Klipper config, no live Gcode run',
        'macros':records,
        'next_action':'REVIEW_NONPRINTING_VAOC_BEFORE_LIVE_POSTPRINT'
            if unsafe else 'REVIEW_CUSTOM_MACROS_AND_RETURN_PATH_BEFORE_LIVE_POSTPRINT'
    }
