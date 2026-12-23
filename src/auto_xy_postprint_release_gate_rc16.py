"""RC16 postprint source-only runtime acceptance gates (Python 3.9).

The old PR40 installer failed on the user's RatOS Pi. No source changes
are authorized by this module. It is a PURE validator of mock/injected
Moonraker read-only snapshots, not a CLI, printer command, nor permission
to print or move. The authoritative printer remains original RC16 with
13/13 owner-verified protections, and postprint beta is NOT installed.

Unknown, missing, in-progress, stopped, stale or inconsistent state
fails closed. It deliberately distinguishes a safe TO ATTEMPT a
source-upgrade from a successful source/runtime-ready upgrade, which
must be established only after actual service restart.
"""
from collections.abc import Mapping

ALLOWED_IDLE=frozenset(('standby','complete','cancelled','error'))
REQUIRED_BASE_SECTIONS=frozenset((
    'auto_xy_gate','auto_xy_ratos_handoff_rc16','gcode_macro END_PRINT',
))
POSTPRINT_SECTION='auto_xy_postprint_rc16'


class ReleaseGateRefused(ValueError):
    def __init__(self,code):
        self.code=code
        super().__init__(code)


def need(value,code):
    if not value:raise ReleaseGateRefused(code)


def _map(value,code):
    need(isinstance(value,Mapping),code)
    return value


def _true(dictionary,key):
    return dictionary.get(key) is True


def _false(dictionary,key):
    return dictionary.get(key) is False


def _base(runtime,printer):
    runtime=_map(runtime,'RUNTIME_SNAPSHOT_MISSING')
    printer=_map(printer,'PRINTER_INFO_MISSING')
    need(printer.get('state')=='ready','KLIPPER_NOT_READY')
    config=_map(_map(runtime.get('configfile'),
                     'CONFIGFILE_STATUS_MISSING').get('config'),
                'ACTIVE_CONFIG_NOT_AVAILABLE')
    need(REQUIRED_BASE_SECTIONS.issubset(config),
         'ORIGINAL_GATE_OR_NATIVE_END_PRINT_NOT_LOADED')
    printstats=_map(runtime.get('print_stats'),'PRINT_STATE_MISSING')
    sd=_map(runtime.get('virtual_sdcard'),'VIRTUAL_SD_STATUS_MISSING')
    vaoc=_map(runtime.get('gcode_macro _VAOC'),
              'NATIVE_VAOC_STATUS_MISSING')
    h=_map(runtime.get('auto_xy_ratos_handoff_rc16'),
           'PROTECTED_HANDOFF_NOT_LOADED')
    stored=_map(_map(runtime.get('save_variables'),
                     'SAVED_VARIABLES_STATUS_MISSING').get('variables'),
                'SAVED_VARIABLES_NOT_AVAILABLE')
    need(printstats.get('state') in ALLOWED_IDLE,
         'PRINTER_PRINT_OR_PAUSE_ACTIVE')
    need(_false(sd,'is_active'),'VIRTUAL_SD_ACTIVITY_UNKNOWN_OR_ACTIVE')
    need(_false(vaoc,'is_started'),'NATIVE_VAOC_ACTIVE_OR_UNKNOWN')
    need(all(_true(h,key) for key in (
        'enabled','armed','sd_api_guarded','resume_api_guarded')),
        'RC16_PROTECTED_HANDOFF_NOT_FULLY_ARMED')
    need(_false(h,'busy'),'PROTECTED_HANDOFF_BUSY_OR_UNKNOWN')
    # Markers MUST be explicit absent/False/zero. No truthy
    # persisted fault or in-progress marker is accepted.
    for key in ('auto_xy_v2_fault','auto_xy_v2_in_progress'):
        need(stored.get(key) in (None,False,0,'0'),
             'UNRESOLVED_SAVED_AUTOXY_FAULT_OR_PROGRESS')
    return runtime,config


def preinstall(runtime,printer):
    """Qualify existing ORIGINAL, protected idle printer, default no addon.

    This is a read-only prerequisite and does not guarantee a later
    restart, source integrity, software installation, or printer movement.
    """
    runtime,config=_base(runtime,printer)
    need(POSTPRINT_SECTION not in config and
         POSTPRINT_SECTION not in runtime,
         'POSTPRINT_ALREADY_LOADED_OR_PARTIALLY_PRESENT')
    need('gcode_macro AUTO_XY_POSTPRINT_NEXT_ON' not in config,
         'POSTPRINT_OPTIONAL_MACROS_ALREADY_LOADED')
    return {
        'gate':'ORIGINAL_RC16_IDLE_READY',
        'postprint_installed':False,
        'safe_to_attempt_source_upgrade':True,
        'printer_print_authorized':False,
        'postprint_motion_authorized':False,
    }


def after_install(runtime,printer):
    """Demand complete actual activation, not only Klipper 'ready'.

    Requires acknowledged original SD/resume protections, exact
    postprint native hook installation, cancel guard, and one-shot
    NEXT/active session default OFF. Never infers printer movement or
    print completion from this status.
    """
    runtime,config=_base(runtime,printer)
    need(POSTPRINT_SECTION in config,
         'POSTPRINT_CONFIG_EXTENSION_NOT_LOADED')
    need('gcode_macro AUTO_XY_POSTPRINT_NEXT_ON' in config
         and 'gcode_macro AUTO_XY_POSTPRINT_NEXT_OFF' in config
         and 'gcode_macro AUTO_XY_POSTPRINT_STATUS' in config,
         'POSTPRINT_OPERATOR_MACROS_NOT_LOADED')
    post=_map(runtime.get(POSTPRINT_SECTION),
              'POSTPRINT_STATUS_OBJECT_MISSING')
    need(_true(post,'enabled'),'POSTPRINT_EXTENSION_DISABLED_OR_MISSING')
    need(_true(post,'hook_installed'),'POSTPRINT_HOOK_NOT_INSTALLED')
    need(post.get('ready_phase')=='HANDLERS_ARMED',
         'POSTPRINT_KLIPPER_READY_ORDER_NOT_CONFIRMED')
    need(_true(post,'cancel_entry_guard_healthy'),
         'NATIVE_CANCEL_ENTRY_GUARD_NOT_HEALTHY')
    need(_false(post,'next_print_armed'),
         'POSTPRINT_NEXT_PRINT_UNEXPECTEDLY_ARMED')
    need(_false(post,'active_postprint_session'),
         'POSTPRINT_SESSION_ACTIVE_OR_UNKNOWN')
    need(_false(post,'owner_mechanical_clearance_ack'),
         'POSTPRINT_OWNER_ACK_NOT_DISARMED')
    return {
        'gate':'POSTPRINT_RUNTIME_GUARDS_VERIFIED',
        'active_original_print_protection':True,
        'next_print_armed':False,
        'owner_trial_required':True,
        'printer_print_authorized':False,
        'postprint_motion_authorized':False,
    }


def original_restored(runtime,printer):
    """Check active original runtime after separately SHA-proven restore.

    Proves only state at the moment of the read-only query, not that
    source files were backed up/restored correctly.
    """
    result=preinstall(runtime,printer)
    return dict(result,gate='ORIGINAL_RUNTIME_READY_AFTER_RESTORE',
                source_restoration_verified_here=False)
