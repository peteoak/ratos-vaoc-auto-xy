"""RC16 final-only postprint guarded coordinator -- OFFLINE integration candidate.

This source deliberately has no Klipper command registration and no standalone
ability to authorize camera motion. A future reviewed addon must provide
independent trusted same-print file/nonce/SD/cancel/stepper live status and
owner-clearance facts; never supply these from raw user G-code parameters.

Only if every independent check passes may this coordinator CALL its supplied
native-camera adapter. It never invokes END_PRINT, rehomes, enables motors,
changes nozzle offsets, resumes virtual SD, or modifies print authorization. Expected
diagnostic faults produce NOT_RUN, with ORIGINAL RatOS END_PRINT still next in
the generated file. Klipper emergency shutdown is not swallowed here.
"""
import math
import time
from collections.abc import Mapping

try:
    from auto_xy_postprint_final_only_policy_rc16 import (
        final_only_preflight,Refuse)
    from auto_xy_postprint_final_only_report_rc16 import final_only_report
except ImportError:
    from .auto_xy_postprint_final_only_policy_rc16 import (
        final_only_preflight,Refuse)
    from .auto_xy_postprint_final_only_report_rc16 import final_only_report

MAX_SECONDS=300.
class FinalOnlyNotRun(RuntimeError):
    pass

def _require(value,message):
    if not value:raise FinalOnlyNotRun(message)

def run_final_only_observation(*,live_evidence,watchdog,observe,
                               report_output=None,monotonic=None,
                               budget_seconds=MAX_SECONDS):
    """Inject separately trusted Klipper status, a guard and VAOC observer.

    Parameters are testable dependencies, not commands loaded into Klipper.
    The caller must authenticate the selected protected file, owner one-shot
    request, both signed markers and cancellation interposer separately.
    Live evidence is required to come from the actual controller on each
    check, not a cached preprint report or user-supplied G-code parameters.
    """
    if type(budget_seconds) not in (int,float) or not math.isfinite(
            budget_seconds) or not 30.<=budget_seconds<=MAX_SECONDS:
        raise ValueError('Invalid final-only observation time budget')
    if not callable(live_evidence) or not callable(watchdog) or not callable(
            observe):
        raise ValueError('Missing trusted final-only observation dependencies')
    if report_output is not None and not callable(report_output):
        raise ValueError('Invalid final-only operator reporter')
    clock=monotonic or time.monotonic
    _require(callable(clock),'Missing trusted monotonic clock')
    baseline=clock()
    result=None
    observer_recovery=None
    def guard():
        _require(clock()-baseline<=budget_seconds,
                 'Final-only observation exceeded time budget')
        watchdog()
        return final_only_preflight(live_evidence())
    try:
        guard()
        guard()
        observed=observe(guard)
        _require(isinstance(observed,Mapping),'No camera observer result')
        if observed.get('status')=='NOT_RUN':
            observer_recovery={
                'manual_vaoc_recovery_may_be_required':bool(
                    observed.get('manual_vaoc_recovery_may_be_required')),
                'native_vaoc_exit_verified':bool(
                    observed.get('native_vaoc_exit_verified')),
            }
        _require(observed.get('status')=='OBSERVED_FINAL_ONLY',
                 str(observed.get('reason') or 'Camera observation not completed'))
        guard()
        result=final_only_report(observed)
        _require(clock()-baseline<=budget_seconds,
                 'Final-only report exceeded time budget')
        guard()
    except (Exception,KeyboardInterrupt) as exc:
        # An optional camera failure is NOT a reason to suppress the normal
        # END_PRINT. Do NOT retry or resume the print automatically.
        result={
            'status':'NOT_RUN',
            'reason':('%s: %s'%(type(exc).__name__,exc))[:240],
            'measurement_type':'ABSOLUTE_FINAL_NOZZLE_XY',
            'drift_since_print_start_mm':None,
            'preprint_baseline_comparable':False,
            'native_end_print_must_follow':True,
            'automatic_retry':False,
            'printer_print_authorized':False,
            'saved_offsets_modified':'UNVERIFIED_AFTER_FAILURE',
        }
    if observer_recovery is not None and result.get('status')=='NOT_RUN':
        result.update(observer_recovery)
        if observer_recovery['manual_vaoc_recovery_may_be_required']:
            result['reason']=(str(result['reason'])[:160]+
                '; NATIVE VAOC EXIT NOT VERIFIED — SUPERVISED RECOVERY REQUIRED')
    if report_output is not None:
        try:report_output(result)
        except Exception:
            # A failed optional console reporter does not own END_PRINT.
            pass
    return result
