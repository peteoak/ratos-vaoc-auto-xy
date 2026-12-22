#!/usr/bin/env python3
"""RC16 opt-in post-print XY drift diagnostic: pure/offline safety state machine.

Not installed on a printer; NO camera access, Klipper G-code, movement,
heater commands, saved variables, file-processing or print notifications.
A printer integration will require a separately reviewed, version-pinned
END_PRINT hook, explicit operator-only travel clearance acknowledgement and authenticated terminal
file marker; never treat this state machine as an on-printer feature.

Prints are already manufactured when this runs. A measured difference is
report-only and must NEVER change offsets, turn motors on/off, release a
held print, suppress native END_PRINT or automatically retry calibration.
"""
import math
import re
import secrets
from collections.abc import Mapping
from datetime import datetime, timezone

FILE_TOKEN = re.compile(r"^[a-f0-9]{64}$")
VALID_MODES = frozenset(("INDEPENDENT", "SINGLE_TOOL", "COPY", "MIRROR"))
TOLERANCE_MM = 0.030
REPEATABILITY_MM = 0.015
MAX_END_DELAY_SECONDS = 300.0


class PostPrintRefused(ValueError):
    pass


def require(test, message):
    if not test:
        raise PostPrintRefused(message)


def point(value, name):
    require(isinstance(value, (list, tuple)) and len(value) == 2 and
            all(type(x) in (float, int) and math.isfinite(x) for x in value),
            "Invalid "+name)
    return [float(value[0]), float(value[1])]


def digest(value):
    require(isinstance(value, str) and FILE_TOKEN.fullmatch(value),
            "Missing/invalid authenticated file digest")
    return value


def _size(z):
    return max(abs(x) for x in z)


def _delta(a,b):
    return [a[i]-b[i] for i in range(2)]


def _rounded(pair):
    return [round(x, 6) for x in pair]


def _report(status, detail, *, token=None, baseline=None, post=None,
            reason=None, context=None, print_already_manufactured=True):
    out={
        "schema": 1,
        "feature": "RC16_POSTPRINT_XY_DIAGNOSTIC_LAB",
        "status": status,
        "reason": str(reason or ""),
        "detail": detail,
        "capture_context": dict(context or {}),
        "print_already_manufactured": print_already_manufactured,
        "printer_print_authorized": False,
        "saved_offsets_modified": False,
        "commissioning_modified": False,
        "normal_end_print_must_continue": True,
        "must_not_change_print_stats_state": True,
        "automatic_retry": False,
    }
    if baseline is not None:
        out["preprint_verified_xy_mm"]=_rounded(baseline)
    if post is not None:
        a,b=post
        out["postprint_readings_xy_mm"]=[_rounded(a),_rounded(b)]
        out["postprint_average_xy_mm"]=_rounded([(a[i]+b[i])/2 for i in (0,1)])
        out["postprint_repeatability_xy_mm"]=_rounded(_delta(b,a))
        out["pre_to_post_drift_xy_mm"]=_rounded(
            _delta(out["postprint_average_xy_mm"], baseline))
        out["postprint_alignment_within_tolerance"]=_size(a)<=TOLERANCE_MM and _size(b)<=TOLERANCE_MM
        out["postprint_repeatability_within_tolerance"]=_size(_delta(b,a))<=REPEATABILITY_MM
    return out


class PostPrintSession:
    """Next print only, RAM-only; never persist an armed flag across restart.

    Integration must bind a nonce+file digest to the trusted prepared file's
    actual final marker IMMEDIATELY before its END_PRINT, not to CANCEL_PRINT.
    All event flags are snapshots of actual printer state that a future
    adapter must authenticate; this class does not certify their provenance.
    """
    def __init__(self):
        self._armed=False
        self._active=None
        self._last=None
        self._generation=0
        self._next_owner_ack=False

    def arm_next(self, *, printer_idle, protected_recovery_pending=False,
                 supervised_operator_clearance_ack=False):
        require(printer_idle and not protected_recovery_pending and self._active is None,
                "Post-print diagnostics can arm only with no active/held print")
        require(type(supervised_operator_clearance_ack) is bool,
                "Operator clearance confirmation must be explicit")
        self._armed=True
        # The owner may explicitly accept mechanical travel responsibility
        # for ONE supervised print.  Never persist across restart or prints.
        self._next_owner_ack=supervised_operator_clearance_ack
        return {"next_print_armed": True, "persistent":False,
                "supervised_owner_clearance_ack":self._next_owner_ack}

    def off(self):
        self._armed=False
        self._next_owner_ack=False
        return {"next_print_armed":False, "active_print_unchanged":self._active is not None}

    def status(self):
        return {"next_print_armed":self._armed,
                "supervised_owner_clearance_ack":self._next_owner_ack if self._armed else False,
                "active":self._active is not None,
                "last_result":None if self._last is None else self._last["status"]}

    def begin(self, *, file_sha256, mode, toolshifts, print_start_verified,
              baseline_xy_mm=None, source="protected_virtual_sd",
              initial_offsets=None, homing_epoch=None,
              initial_temperature=None, marker_nonce=None):
        require(self._active is None, "Cannot bind a second print to post-print diagnostics")
        token=digest(file_sha256)
        require(mode in VALID_MODES and type(toolshifts) is int and toolshifts>=0,
                "Unrecognized native RatOS mode/toolshifts")
        if not self._armed:
            return {"armed":False,"result":"NOT_ARMED"}
        owner_ack=self._next_owner_ack
        self._next_owner_ack=False
        # One-shot opt-in consumed at the FIRST attempted print, including
        # non-eligible mode, disabled AutoXY or rejected protected start.
        self._armed=False
        if (mode!="INDEPENDENT" or toolshifts==0):
            self._last=_report("SKIPPED","Next print did not use independent dual-tool IDEX",
                               reason="NON_DUAL_TOOL",print_already_manufactured=False)
            return {"armed":False,"result":"SKIPPED_NON_DUAL_TOOL"}
        if source!="protected_virtual_sd" or print_start_verified is not True:
            self._last=_report("SKIPPED","No trusted new start-of-print alignment",
                               reason="NO_VERIFIED_START",print_already_manufactured=False)
            return {"armed":False,"result":"SKIPPED_UNVERIFIED_START"}
        baseline=point(baseline_xy_mm,"same-print pre-print verified XY error")
        offsets=point(initial_offsets,"saved X/Y offsets")
        require(isinstance(homing_epoch,str) and len(homing_epoch)>=8,
                "No fresh same-print physical-homing epoch")
        require(isinstance(initial_temperature,Mapping) and
                all(type(initial_temperature.get(k)) in (float,int)
                    and math.isfinite(initial_temperature[k])
                    for k in ("bed","t0","t1")),
                "Missing initial camera thermal snapshot")
        self._generation+=1
        # Deliberately ephemeral, 32-byte random nonce; a generated file
        # must embed the marker under audited protected-file processing.
        if marker_nonce is not None:
            nonce=digest(marker_nonce)
        else:
            nonce=secrets.token_hex(32)
        self._active={
            "generation":self._generation,
            "file_sha256":token,
            "marker_nonce":nonce,
            "file_done_marker":False,
            "end_preflight_ok":False,
            "mode":mode,
            "baseline":baseline,
            "offsets":offsets,
            "homing_epoch":homing_epoch,
            "initial_temperature":dict(initial_temperature),
            "supervised_owner_clearance_ack":owner_ack,
        }
        return {"armed":True,"result":"BOUND_TO_NEXT_PRINT",
                "required_terminal_nonce":nonce}

    def abandon(self, reason="CANCELLED_OR_RESET"):
        self._armed=False
        self._next_owner_ack=False
        if self._active is not None:
            self._last=_report("NOT_RUN",
                    "Original print was cancelled, reset or no longer safe",
                    reason=reason,print_already_manufactured=False)
            self._active=None
        return self._last

    def witness_final_marker(self, *, nonce, file_sha256, from_trusted_processed_file):
        active=self._active
        require(active is not None,"No active post-print print")
        require(from_trusted_processed_file is True
                and digest(file_sha256)==active["file_sha256"]
                and isinstance(nonce,str) and
                secrets.compare_digest(nonce,active["marker_nonce"]),
                "Untrusted, cancelled or unrelated print-end marker")
        require(not active["file_done_marker"],"Duplicate terminal marker")
        active["file_done_marker"]=True
        return {"terminal_marker_confirmed":True}

    def _guard_end(self, *, active, file_sha256, status, sd_active,
                   motors_enabled, homing_epoch, current_offsets,
                   vaoc_active, autoxy_fault, travel_clearance_receipt,
                   camera_temperature_safe, camera_identity_verified):
        if not active["file_done_marker"]:
            raise PostPrintRefused("No trusted generated-file terminal marker; CANCEL_PRINT may call END_PRINT")
        if digest(file_sha256)!=active["file_sha256"]:
            raise PostPrintRefused("Virtual-SD file switched at end of print")
        if status!="printing" or sd_active is not True:
            raise PostPrintRefused("Print no longer actively executing its own END_PRINT")
        if motors_enabled is not True or homing_epoch!=active["homing_epoch"]:
            raise PostPrintRefused("Motors disabled or homing was repeated after initial verification")
        if _rounded(point(current_offsets,"ending XY offsets"))!=_rounded(active["offsets"]):
            raise PostPrintRefused("Saved XY offsets changed during print")
        if vaoc_active is not False or autoxy_fault is not False:
            raise PostPrintRefused("VAOC active or AutoXY safety fault latched")
        # Two distinct clearance routes:
        # 1) qualified automated travel-route/finished-part proof, or
        # 2) an explicit one-shot owner acknowledgement BEFORE print start,
        #    with a second per-print confirmation in the end evidence.
        # The second is available ONLY in supervised diagnostics, and its
        # source must eventually be authenticated by the Klipper adapter.
        # Never allow end-of-print G-code alone to invent consent.
        require(isinstance(travel_clearance_receipt,Mapping),
                "No post-print travel clearance evidence")
        physically_qualified=(
            travel_clearance_receipt.get("safe_path_qualified") is True
            and travel_clearance_receipt.get("part_height_known") is True
            and travel_clearance_receipt.get("clearance_physically_verified") is True)
        owner_supervised=(
            active.get("supervised_owner_clearance_ack") is True
            and travel_clearance_receipt.get("owner_acknowledged_before_start") is True
            and travel_clearance_receipt.get("owner_supervised_test") is True
            and travel_clearance_receipt.get("print_session_generation")==
                active["generation"])
        require(physically_qualified or owner_supervised,
                "No qualified route or explicit one-print owner supervised clearance acknowledgement")
        if camera_temperature_safe is not True:
            raise PostPrintRefused("Nozzle temperature outside safe camera measurement band")
        if camera_identity_verified is not True:
            raise PostPrintRefused("Commissioned nozzle/camera identity not independently verified")

    def preflight_end(self, *, file_sha256, status, sd_active, motors_enabled,
                      homing_epoch, current_offsets, vaoc_active, autoxy_fault,
                      travel_clearance_receipt, camera_temperature_safe,
                      camera_identity_verified):
        """Evidence-only preflight: fail/skip before any proposed motion.

        Even a pass here NEVER grants movement. A printer-specific clearance
        and live movement implementation must be independently qualified.
        """
        active=self._active
        if active is None:
            return {"evidence":"NOT_ARMED","printer_motion_authorized":False}
        try:
            self._guard_end(active=active,file_sha256=file_sha256,
                status=status,sd_active=sd_active,motors_enabled=motors_enabled,
                homing_epoch=homing_epoch,current_offsets=current_offsets,
                vaoc_active=vaoc_active,autoxy_fault=autoxy_fault,
                travel_clearance_receipt=travel_clearance_receipt,
                camera_temperature_safe=camera_temperature_safe,
                camera_identity_verified=camera_identity_verified)
            active["end_preflight_ok"]=True
            clearance_mode=(
                "OWNER_SUPERVISED_ACK" if active["supervised_owner_clearance_ack"]
                and travel_clearance_receipt.get("owner_supervised_test") is True
                else "PHYSICALLY_VERIFIED")
            active["clearance_mode"]=clearance_mode
            return {"evidence":"ELIGIBLE_FOR_SEPARATE_SUPERVISED_REVIEW",
                    "clearance_mode":clearance_mode,
                    "printer_motion_authorized":False}
        except (PostPrintRefused,TypeError,ValueError,KeyError) as exc:
            self._active=None
            self._last=_report("NOT_RUN","Post-print measurement was unsafe or incomplete",
                               reason=str(exc))
            return {"evidence":"REFUSED","reason":str(exc),
                    "printer_motion_authorized":False}

    def finish(self, *, file_sha256, status, sd_active, motors_enabled,
               homing_epoch, current_offsets, vaoc_active, autoxy_fault,
               travel_clearance_receipt, camera_temperature_safe,
               captured_readings, camera_identity_verified,
               camera_capture_evidence=None,
               now_monotonic=None, measurement_latency_s=0.0):
        """Called before native parking/M84; *never* raises for unsafe status.

        Does NOT perform/cause measurement: safe future adapter must execute
        physically qualified captures and return their results. A skip or
        failure must leave native END_PRINT free to finish regardless.
        """
        active=self._active
        self._active=None
        if active is None:
            return None
        try:
            if active.get("end_preflight_ok") is not True:
                raise PostPrintRefused("Live capture attempted without prior no-motion safety preflight")
            self._guard_end(active=active,file_sha256=file_sha256,
                status=status,sd_active=sd_active,motors_enabled=motors_enabled,
                homing_epoch=homing_epoch,current_offsets=current_offsets,
                vaoc_active=vaoc_active,autoxy_fault=autoxy_fault,
                travel_clearance_receipt=travel_clearance_receipt,
                camera_temperature_safe=camera_temperature_safe,
                camera_identity_verified=camera_identity_verified)
            require(type(measurement_latency_s) in (float,int)
                    and math.isfinite(measurement_latency_s)
                    and 0<=measurement_latency_s<=MAX_END_DELAY_SECONDS,
                    "End-check cooling/camera measurement exceeded bounded duration")
            require(isinstance(captured_readings,(list,tuple))
                    and len(captured_readings)==2,
                    "Two separately captured post-print images/measurements required")
            # At least two distinct independently measured T0/T1 image
            # pairs; refusing reused JPEGs and synthetic repeated readings.
            require(isinstance(camera_capture_evidence,(list,tuple))
                    and len(camera_capture_evidence)==2,
                    "Two fresh T0/T1 camera evidence pairs required")
            digests=[]
            capture_times=[]
            for pair in camera_capture_evidence:
                require(isinstance(pair,Mapping)
                        and set(pair)=={"t0_sha256","t1_sha256",
                                      "completed_monotonic_s"},
                        "Missing complete raw camera capture provenance")
                digests.extend([digest(pair["t0_sha256"]),
                                digest(pair["t1_sha256"])])
                tm=pair["completed_monotonic_s"]
                require(type(tm) in (int,float) and math.isfinite(tm)
                        and tm>=0,"Invalid camera capture timestamp")
                capture_times.append(float(tm))
            require(len(set(digests))==4,"Post-print measurements reused a camera frame")
            require(.25<=capture_times[1]-capture_times[0]<=120.,
                    "Repeated post-print camera checks were not independently timed")
            a,b=(point(row,"fresh post-print XY error")
                 for row in captured_readings)
            # No correction/offset write exists here, no live print resume.
            if _size(_delta(b,a))>REPEATABILITY_MM:
                state="UNSTABLE"
                description="Post-print readings disagreed; alignment cannot be trusted"
            elif _size(a)>TOLERANCE_MM or _size(b)>TOLERANCE_MM:
                state="DRIFT_OUT_OF_TOLERANCE"
                description="Print finished; XY nozzle alignment is outside tolerance"
            else:
                state="PASS"
                description="Post-print nozzle XY alignment reverified in tolerance"
            result=_report(state,description,baseline=active["baseline"],post=(a,b))
            result["clearance_basis"]=active.get("clearance_mode","UNKNOWN")
            result["mechanical_clearance_independently_verified"]=(
                active.get("clearance_mode")=="PHYSICALLY_VERIFIED")
            result["postprint_capture_sha256"]=[{
                "t0_sha256":camera_capture_evidence[i]["t0_sha256"],
                "t1_sha256":camera_capture_evidence[i]["t1_sha256"]
            } for i in range(2)]
        except (PostPrintRefused,TypeError,ValueError,KeyError) as exc:
            result=_report("NOT_RUN","Post-print measurement was unsafe or incomplete",
                           reason=str(exc))
        self._last=result
        return result
