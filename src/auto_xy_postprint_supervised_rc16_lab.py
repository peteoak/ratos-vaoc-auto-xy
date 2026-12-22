"""RC16 supervised postprint DIAGNOSTIC call coordinator (not installed).

Coordinates the existing one-use in-RAM PostPrintSession, exact successful
generated-file origin and actual two-pass native VAOC camera adapter.
No direct Klipper register_command, config edits or handler interception.
Only a future exact-pinned controller can call this from an authenticated
_USER_END_PRINT_PARK hook before RatOS announces Done/M84.

This module NEVER changes saved offsets, re-authorizes a protected print or
delays native END_PRINT after its own bounded failure.
"""
import math
import re
import time

from auto_xy_postprint_measure_rc16_lab import (
    execute_two_postprint_measurements,
)


def _plain(value, limit=150):
    value=' '.join(str(value or '').replace('|',' ').replace('\r',' ')
                   .replace('\n',' ').split())
    value=re.sub(r'(?i)//\s*action:prompt[^\s]*','[invalid-ui-control]',value)
    value=re.sub(r'(?i)\b(?:M24|RESUME|CANCEL_PRINT|SDCARD_PRINT_FILE)\b',
                 '[disabled-control]',value)
    return value[:limit]


def _display(gcmd, result):
    """Console-only status, no Mainsail popup requiring UI while END_PRINT waits."""
    status=result.get('status') or 'NOT_RUN'
    try:
        if status in ('PASS','DRIFT_OUT_OF_TOLERANCE','UNSTABLE'):
            a,b=result['postprint_readings_xy_mm']
            drift=result['pre_to_post_drift_xy_mm']
            gcmd.respond_info('AutoXY post-print diagnostic %s: reading1 X=%+.5f Y=%+.5f mm; '
                'reading2 X=%+.5f Y=%+.5f mm; drift since start X=%+.5f Y=%+.5f mm; '
                'no saved offsets modified. Continuing ordinary RatOS END_PRINT.'%
                (status,a[0],a[1],b[0],b[1],drift[0],drift[1]))
        else:
            gcmd.respond_info('AutoXY post-print diagnostic NOT RUN: %s. '
                              'No offset correction requested; verify saved offsets if motion was interrupted. Normal END_PRINT continues.'%
                              _plain(result.get('reason'),160))
    except Exception:
        pass


def perform_postprint_diagnostic(*, gate, session, origin_readonly, snapshot,
                                 gcmd, now_monotonic=None,
                                 observer=execute_two_postprint_measurements):
    """Read-only beta pipeline with no print or move authorization itself.

    origin_readonly() must prove this specific Klipper CANCEL_PRINT interposer
    remains healthy, *this* generated file success end command is currently
    executing, and the original valid print continues. It is called before
    and repeatedly during/after camera measurement; the adapter handles
    movement only from an authenticated, owner-selected context.
    snapshot() must return validated live Klipper status (never G-code args).
    """
    result=None
    began=time.monotonic()
    def guard():
        evidence=origin_readonly()
        if (not isinstance(evidence,dict)
                or evidence.get('passed_origin_and_system_guards') is not True
                or evidence.get('cancel_requested') is not False):
            raise RuntimeError('Post-print success origin/cancellation guard was lost')
        return True
    try:
        guard()
        details=snapshot()
        if not isinstance(details,dict):
            raise RuntimeError('No authoritative live end-of-print state')
        allowed={
            'file_sha256','status','sd_active','motors_enabled',
            'homing_epoch','current_offsets','vaoc_active','autoxy_fault',
            'travel_clearance_receipt','camera_temperature_safe',
            'camera_identity_verified'}
        if set(details)!=allowed:
            raise RuntimeError('Incomplete post-print live safety evidence')
        pre=session.preflight_end(**details)
        if pre.get('evidence')!='ELIGIBLE_FOR_SEPARATE_SUPERVISED_REVIEW':
            raise RuntimeError(pre.get('reason') or 'Post-print safety preflight refused')
        # The owner acknowledged clearance only for this ONE print; the gate
        # and camera engine still protect homing, nozzle temps and offset state.
        observation=observer(gate,gcmd,guard)
        if observation.get('status')!='OBSERVED':
            raise RuntimeError(observation.get('reason') or
                               'Post-print camera measurement refused')
        if observation.get('offsets_modified') is not False:
            raise RuntimeError('Post-print offset integrity not confirmed')
        guard()
        current=snapshot()
        if not isinstance(current,dict) or set(current)!=allowed:
            raise RuntimeError('Post-print live status changed format after camera measurement')
        elapsed=(time.monotonic() if now_monotonic is None else now_monotonic())-began
        result=session.finish(
            **current,
            captured_readings=observation['readings_xy_mm'],
            camera_capture_evidence=observation['camera_capture_evidence'],
            measurement_latency_s=max(0.,elapsed))
        if not isinstance(result,dict):
            raise RuntimeError('No final one-use post-print diagnostic classification')
    except (Exception,KeyboardInterrupt) as exc:
        result={
            'status':'NOT_RUN','reason':_plain(exc,250),
            'normal_end_print_must_continue':True,
            'printer_print_authorized':False,
            'saved_offsets_modified':'UNVERIFIED_ON_FAILURE',
            'commissioning_modified':False,
            'automatic_retry':False,
        }
        # Irrespective of failures, invalidate any unfinished RAM-only
        # diagnostic record; do not call virtual-SD resume or native END_PRINT
        # from inside this function.
        try:session.abandon('POSTPRINT_DIAGNOSTIC_NOT_RUN')
        except Exception:pass
    _display(gcmd,result)
    return result
