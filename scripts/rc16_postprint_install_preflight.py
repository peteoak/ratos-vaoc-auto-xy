#!/usr/bin/env python3
"""Read-only RatOS/AutoXY RC16 post-print diagnostic installation preflight.

READS ONLY Moonraker's loopback /printer/objects/list and /printer/objects/query
and a bounded inventory of regular .cfg files in the printer config folder.
It sends no gcode, never changes settings, heaters, firmware or printer files,
and NEVER asserts that the post-print live-camera feature is ready to install.

Displays only summary metadata and SHA256 of relevant macros, not their
G-code text, private camera URLs, filenames, credentials or offset values.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import stat
from urllib.request import urlopen
from urllib.parse import quote

DEFAULT_CONFIG_ROOT = Path('/home/pi/printer_data/config')
END_MACROS = (
    'END_PRINT', 'CANCEL_PRINT', '_USER_END_PRINT_BEFORE_HEATERS_OFF',
    '_USER_END_PRINT_AFTER_HEATERS_OFF', '_USER_END_PRINT_PARK',
    '_USER_END_PRINT_FINISHED', '_END_PRINT_AFTER_HEATERS_OFF',
    '_END_PRINT_PARK',
)
MAX_CONFIG_FILES = 450
MAX_CFG_BYTES = 3 * 1024 * 1024
MAX_TOTAL_CFG_BYTES = 16 * 1024 * 1024
SECTION = re.compile(r'(?m)^[ \t]*\[gcode_macro\s+([^\]\r\n]+)\]\s*$')
RISK_COMMANDS = {
    'HOME': re.compile(r'\bG28\b', re.I),
    'DISABLE_MOTORS': re.compile(r'\bM84\b|\bM18\b|SET_STEPPER_ENABLE', re.I),
    'VAOC': re.compile(r'\b_VAOC(?:_[A-Z_]+)?\b', re.I),
    'OFFSETS': re.compile(r'SET_GCODE_OFFSET|SET_DUAL_CARRIAGE', re.I),
    'CANCEL': re.compile(r'\bCANCEL_PRINT\b', re.I),
    'RESTART': re.compile(r'\b(?:FIRMWARE_RESTART|RESTART)\b', re.I),
    'PRINT_COMPLETE': re.compile(r'\bEND_PRINT\b', re.I),
}


def summarize_macro(text):
    if text is None:
        return {'present': False}
    if not isinstance(text, str):
        return {'present': True, 'valid': False}
    return {
        'present': True,
        'sha256_prefix': hashlib.sha256(text.encode('utf-8')).hexdigest()[:20],
        'bytes': len(text.encode('utf-8')),
        'motion_or_print_tokens': sorted(name for name, pattern in RISK_COMMANDS.items()
                                         if pattern.search(text)),
    }


def summarize_active_config(config):
    if not isinstance(config, dict):
        return {'available': False, 'macros': {name: {'present': False} for name in END_MACROS}}
    normalized = {}
    for key, section in config.items():
        if isinstance(key, str) and key.lower().startswith('gcode_macro '):
            name = key[len('gcode_macro '):].upper()
            normalized[name] = section
    macros = {}
    for name in END_MACROS:
        section = normalized.get(name)
        gcode = section.get('gcode') if isinstance(section, dict) else None
        macros[name] = (summarize_macro(gcode) if isinstance(section, dict)
                        else {'present': True, 'valid': False}) if name in normalized else {'present': False}
    return {
        'available': True,
        'macros': macros,
        'auto_xy_gate_section_present': 'auto_xy_gate' in config,
        'ratos_handoff_section_present': 'auto_xy_ratos_handoff_rc16' in config,
        'dual_carriage_section_present': any(
            isinstance(x, str) and x.startswith('dual_carriage') for x in config),
    }


def summarize_status(objects, available):
    if not isinstance(objects, dict):
        objects = {}
    printer_state = objects.get('print_stats', {}).get('state', 'UNKNOWN')
    sd_active = objects.get('virtual_sdcard', {}).get('is_active', 'UNKNOWN')
    vaoc = objects.get('gcode_macro _VAOC', {}).get('is_started', 'UNKNOWN')
    handoff = objects.get('auto_xy_ratos_handoff_rc16')
    if isinstance(handoff, dict):
        guard = {key: handoff.get(key, 'UNKNOWN') for key in (
            'enabled', 'armed', 'sd_api_guarded', 'resume_api_guarded')}
    else:
        guard = {'available': False}
    return {
        'moonraker_status_available': bool(objects),
        'state': str(printer_state)[:32],
        'virtual_sd_active': sd_active if type(sd_active) is bool else 'UNKNOWN',
        'native_vaoc_started': vaoc if type(vaoc) is bool else 'UNKNOWN',
        'protected_handoff': guard,
        'printer_idle_now': (printer_state in ('standby', 'complete', 'cancelled')
                             and sd_active is False and vaoc is False),
        'queried_status_objects': sorted(set(available) & set(objects)),
        'status_is_only_a_snapshot': True,
    }


def _get_json(url):
    with urlopen(url, timeout=5) as response:
        if getattr(response, 'status', 200) != 200:
            raise OSError('Moonraker refused read-only status')
        raw = response.read(7*1024*1024+1)
    if len(raw) > 7*1024*1024:
        raise OSError('Moonraker status response too large')
    result = json.loads(raw)
    return result.get('result', {}) if isinstance(result, dict) else {}


def get_moonraker():
    base = 'http://127.0.0.1:7125'
    available = _get_json(base+'/printer/objects/list').get('objects', [])
    if not isinstance(available, list):
        raise OSError('Unexpected Moonraker object list')
    requested = [name for name in (
        'configfile', 'print_stats', 'virtual_sdcard', 'gcode_macro _VAOC',
        'auto_xy_ratos_handoff_rc16') if name in available]
    if 'configfile' not in requested:
        raise OSError('No active Klipper configfile object available')
    query = '&'.join(quote(name, safe='') for name in requested)
    reply = _get_json(base+'/printer/objects/query?'+query)
    status = reply.get('status', {})
    if not isinstance(status, dict):
        raise OSError('Moonraker supplied invalid object status')
    cfg = status.get('configfile', {}).get('config', {})
    return summarize_active_config(cfg), summarize_status(status, available)


def scan_local_cfg(root):
    """Fallback source inventory; NEVER assume found files are loaded in Klipper."""
    if root.is_symlink() or not root.is_dir():
        return {'available': False, 'reason': 'config directory unavailable'}
    found = {}
    files_examined = 0
    bytes_examined = 0
    # Files may be included from elsewhere; this is NOT an active-config proof.
    for path in sorted(root.rglob('*.cfg')):
        if files_examined >= MAX_CONFIG_FILES:
            break
        try:
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink > 1:
                continue
            if info.st_size > MAX_CFG_BYTES or info.st_size < 0:
                continue
            if bytes_examined + info.st_size > MAX_TOTAL_CFG_BYTES:
                break
            # Never follow symlinked parent trees, including included dirs.
            if any(parent.is_symlink() for parent in path.parents if parent != root):
                continue
            source = path.read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        files_examined += 1
        bytes_examined += info.st_size
        headers = list(SECTION.finditer(source))
        for i, match in enumerate(headers):
            name = match.group(1).strip().upper()
            if name not in END_MACROS:
                continue
            end = headers[i+1].start() if i+1 < len(headers) else len(source)
            body = source[match.end():end]
            found.setdefault(name, []).append(summarize_macro(body))
    # No source file paths or content are exposed. Source duplicates are
    # listed only by count; runtime configfile takes precedence.
    return {'available': True, 'source_only_not_active_config': True,
            'files_examined': files_examined,
            'macros_found': {name: {
                'definitions': len(found.get(name, [])),
                'possible_conflict': len(found.get(name, [])) > 1,
                'source_hashes': sorted({x['sha256_prefix'] for x in found.get(name, [])})
            } for name in END_MACROS}}


def audit(root=DEFAULT_CONFIG_ROOT, read_source=True):
    result = {
        'tool': 'RC16_POSTPRINT_READ_ONLY_INSTALL_READINESS',
        'purpose': 'Determine what still needs validation before live postprint XY verification',
        'live_postprint_feature_installed': 'NOT_ESTABLISHED',
        'ready_to_install_live_postprint_camera_motion': False,
        'changes_made_to_printer': False,
        'gcode_or_movement_sent': False,
        'physical_finished_part_clearance_qualified': False,
        'postprint_terminal_marker_in_generated_file': 'NOT_ESTABLISHED',
        'audit_does_not_modify_ratOS_end_print': True,
        'no_heaters_or_motors_changed': True,
        'source_version_pinned_install_not_yet_available': True,
    }
    try:
        active, status = get_moonraker()
        result['active_klipper_config'] = active
        result['current_printer_status'] = status
    except (OSError, TimeoutError, ValueError, TypeError) as exc:
        result['moonraker_query'] = {
            'available': False, 'error_type':type(exc).__name__,
            'note':'No assumption about active printer configuration. No changes made.'}
    if read_source:
        result['local_cfg_inventory'] = scan_local_cfg(root)
    result['next_action'] = (
        'Engineer must review installed RatOS END_PRINT hook ownership, verify '
        'safe travel around a finished object and complete a transactional '
        'live adapter with terminal print marker, timeout and rollback. '
        'Do not install the PR35 offline-only lab as though it were live.')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--no-local-scan', action='store_true')
    args = parser.parse_args()
    print(json.dumps(audit(read_source=not args.no_local_scan),
                     indent=2, sort_keys=True, default=str))
    print('READ_ONLY — no files created, no G-code sent, no printer settings changed.')


if __name__ == '__main__':
    main()
