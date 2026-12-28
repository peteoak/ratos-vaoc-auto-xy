"""RC16 OWNER-SUPERVISED post-print XY alignment opt-in beta.

Only eligible independent T0/T1 protected virtual-SD prints are sealed by the
matching versioned handoff worker. A one-print consent allows the camera route
chosen by the printer owner. All software interlocks remain active.

This extension executes native VAOC motion only from an authenticated
generated-file terminal inside RatOS _USER_END_PRINT_PARK and never writes XY
offsets or changes normal print start. The helper modules are in the SAME
trusted source directory as this Klipper extension, copied by a version-pinned
transactional installer. No separate G-code postprocessor is needed.
"""
import logging
import math
import os
from pathlib import Path
import re
import sys

_SOURCE_DIR=str(Path(__file__).resolve().parent)
if _SOURCE_DIR not in sys.path:
    sys.path.insert(0,_SOURCE_DIR)

from auto_xy_postprint_rc16_supervised import PostPrintSession
from auto_xy_postprint_end_origin_rc16_lab import PostPrintEndOrigin, EndOriginRefused
from auto_xy_postprint_cancel_interceptor_rc16_lab import (
    CancelIntentInterceptor,
)
from auto_xy_postprint_supervised_rc16_lab import perform_postprint_diagnostic
from auto_xy_postprint_measure_rc16_lab import (
    execute_two_postprint_measurements,
)

_SHA=re.compile(r'^[a-f0-9]{64}$')
_NAME=re.compile(r'^__AutoXY_RC16_[a-z0-9A-Z_-]+\.gcode$')


class PostprintRefusal(RuntimeError):
    pass


def require(x,why):
    if not x:raise PostprintRefusal(why)


class AutoXYPostprintRC16:
    """Installed, RAM-only addon. Never modifies RatOS END_PRINT/CANCEL_PRINT bodies."""
    cmd_AUTOXY_POSTPRINT_NEXT_ON_help=(
        'Owner explicitly accepts mechanical clearance for NEXT one supervised print')
    def __init__(self,config):
        self.printer=config.get_printer()
        self.gcode=self.printer.lookup_object('gcode')
        self.reactor=self.printer.get_reactor()
        self.session=PostPrintSession()
        self.origin=PostPrintEndOrigin()
        self.enabled=config.getboolean('enabled',False)
        self.max_end_seconds=config.getfloat(
            'max_end_seconds',300.,minval=60.,maxval=300.)
        self.cooling_wait_seconds=config.getfloat(
            'cooling_wait_seconds',220.,minval=30.,maxval=260.)
        self._handoff=None
        self.gate=None
        self._prepared=None
        # A native virtual-SD file open emits reset_file BEFORE printing.
        # The handoff explicitly opens a tightly scoped one-use exception
        # for that reset; real cancel/unload/reset events still invalidate.
        self._expected_sd_open=None
        self._expected_sd_open_reset_seen=False
        self._end_active=False
        self._start_epoch=None
        self._start_motor_signature=None
        self._cancel_interceptor=None
        self._native_hook=None
        self._native_finish=None
        self._hook_installed=False
        # klippy:ready listener order follows config construction order.
        # The handoff may receive ready AFTER this addon. Never mistake
        # a not-yet-armed handoff for a permanent incompatible source.
        self._ready_event_seen=False
        self._ready_phase='NOT_READY'
        self._last_result=None
        self._next_print_refused=''
        self.gcode.register_command(
            'AUTOXY_POSTPRINT_NEXT_ON',self.cmd_next_on,
            desc=self.cmd_AUTOXY_POSTPRINT_NEXT_ON_help)
        self.gcode.register_command('AUTOXY_POSTPRINT_NEXT_OFF',self.cmd_next_off)
        self.gcode.register_command('AUTOXY_POSTPRINT_STATUS',self.cmd_status)
        self.gcode.register_command(
            'AUTOXY_POSTPRINT_SUCCESS_END',self.cmd_success_end)
        self.printer.register_event_handler('klippy:ready',self._on_ready)
        for event in ('virtual_sdcard:reset_file','klippy:shutdown',
                      'homing:home_rails_begin','stepper_enable:motor_off'):
            self.printer.register_event_handler(
                event,lambda *args,_event=event:self._invalidate_on_event(_event))

    def get_status(self,eventtime):
        state=self.session.status()
        return {'enabled':bool(self.enabled),
                'hook_installed':bool(self._hook_installed),
                'ready_phase':self._ready_phase,
                'next_print_armed':bool(state['next_print_armed']),
                'owner_mechanical_clearance_ack':bool(state['supervised_owner_clearance_ack']),
                'active_postprint_session':bool(state['active']),
                'cancel_entry_guard_healthy':bool(
                    self._cancel_interceptor and self._cancel_interceptor.healthy()),
                'last_result':None if self._last_result is None else self._last_result.get('status')}

    def _clear(self, reason, preserve_origin=False):
        self._expected_sd_open=None
        self._expected_sd_open_reset_seen=False
        self.session.abandon(reason)
        if not preserve_origin:
            self.origin.invalidate(reason)
        self._next_print_refused=str(reason)[:200]
        # Pending protected file proof is retained through a motor disable
        # so its final token can STILL run ordinary END_PRINT safely.
        if not preserve_origin:
            self._prepared=None
            self._start_epoch=None
            self._start_motor_signature=None

    def _invalidate_on_event(self,event):
        # A real Klipper SDCARD_PRINT_FILE opens a newly selected file by
        # calling reset_file. The protected RC16 coordinator has already
        # accepted the exact sealed terminal token BEFORE native open.
        # Do not discard that token for the ONE reset from this specific
        # guarded open. Another reset (including manual/cancel/reset after
        # the file has opened) must still invalidate its trusted origin.
        if event=='virtual_sdcard:reset_file' and self._expected_sd_open:
            prep=self._prepared
            handoff=self._handoff
            if (prep is not None and
                    prep['filename']==self._expected_sd_open and
                    not self._expected_sd_open_reset_seen and
                    handoff is not None and handoff.busy and
                    self._hook_installed):
                self._expected_sd_open_reset_seen=True
                return
        # When canceled, source validity is gone. During a physical motor-
        # off/rehome, only diagnostic authorization is invalidated; the
        # existing file's sealed END_PRINT must remain callable for cleanup.
        keep=event in ('homing:home_rails_begin','stepper_enable:motor_off')
        if event=='virtual_sdcard:reset_file' and self._end_active:
            # The genuine file finished END_PRINT first. Do not interrupt its
            # in-progress normal park/motor cleanup due to a status update.
            return
        self._clear('POSTPRINT_'+event.replace(':','_').upper(),
                    preserve_origin=keep)

    def _on_cancel_requested(self):
        self._clear('USER_CANCEL_BEFORE_END_PRINT')
        self._last_result={'status':'NOT_RUN',
                           'reason':'Operator CANCEL_PRINT invalidated postprint'}

    def _on_ready(self):
        self._ready_event_seen=True
        if not self.enabled:
            self._ready_phase='DISABLED_BY_CONFIG'
            return
        self._install_hooks_if_ready()

    def on_protected_handoff_armed(self):
        """Second possible activation order: handoff ready after addon ready.

        Do not install hooks until BOTH components have received their own
        Klipper-ready activation. This callback is only invoked by the
        verified RC16 handoff after it has finished installing SD/resume
        guards and set installed=True.
        """
        if self._ready_event_seen and self.enabled:
            self._install_hooks_if_ready()

    def _install_hooks_if_ready(self):
        if self._hook_installed:
            return
        self.gate=self.printer.lookup_object('auto_xy_gate',None)
        self._handoff=self.printer.lookup_object(
            'auto_xy_ratos_handoff_rc16',None)
        require(self.gate is not None and self._handoff is not None
                and getattr(self.gate,'protected_print_enabled',False),
                'Missing protected RC16 gate and handoff objects')
        if not getattr(self._handoff,'installed',False):
            self._ready_phase='WAITING_FOR_PROTECTED_HANDOFF_READY'
            return
        require(getattr(self._handoff,'_postprint',None) is self,
                'Postprint not bound by the reviewed active handoff')
        # Klipper may change internal command dispatch layouts between
        # RatOS/Klipper versions. The CANCEL_PRINT guard requires that
        # gcode_handlers and ready_gcode_handlers are the SAME dict.
        # Check this BEFORE replacing any native handler, not only when
        # attempting to attach the cancellation interposer afterward.
        ready=getattr(self.gcode,'ready_gcode_handlers',None)
        live=getattr(self.gcode,'gcode_handlers',None)
        require(isinstance(ready,dict) and live is ready,
                'Unreviewed Klipper dispatch handlers; no postprint hooks installed')
        self._ready_phase='INSTALLING_HANDLERS'
        old=[]
        try:
            for name,handler in (
                ('_USER_END_PRINT_PARK',self.cmd_end_hook),
                ('AUTOXY_PRINT_FINISH_GATE',self.cmd_verified_start)):
                native=self.gcode.register_command(name,None)
                require(callable(native),'Native RatOS/AutoXY hook missing: '+name)
                old.append((name,native,handler))
                self.gcode.register_command(name,handler)
            self._native_hook=old[0][1]
            self._native_finish=old[1][1]
            interposer=CancelIntentInterceptor(self.gcode,self._on_cancel_requested)
            interposer.install()
            require(interposer.healthy(),'Unable to prove CANCEL_PRINT early invalidation')
            self._cancel_interceptor=interposer
            self._hook_installed=True
            self._ready_phase='HANDLERS_ARMED'
        except Exception:
            self._ready_phase='HOOK_REGISTRATION_REFUSED'
            try:
                if self._cancel_interceptor is not None:
                    self._cancel_interceptor.uninstall()
            finally:
                # Failed Klipper registration can leave a native hook
                # temporarily removed. Restore EVERY prior handler even
                # when registration of another hook itself still raises.
                # The fallback is permissible only for the exact audited
                # Klipper handler table, never after third-party replacement.
                for name,native,ours in reversed(old):
                    table=getattr(self.gcode,'ready_gcode_handlers',None)
                    live=getattr(self.gcode,'gcode_handlers',None)
                    if (not isinstance(table,dict) or live is not table
                            or table.get(name) not in (None,ours,native)):
                        raise PostprintRefusal(
                            'Cannot restore native G-code command: ownership changed')
                    try:
                        self.gcode.register_command(name,None)
                        self.gcode.register_command(name,native)
                    except Exception:
                        # The same registration API may reject restoration.
                        # Use the already validated shared dispatch mapping
                        # only while there is no other registered owner.
                        if table.get(name) not in (None,ours,native):
                            raise PostprintRefusal(
                                'Native hook replaced during rollback')
                        table[name]=native
                    require(table.get(name) is native,
                            'Native hook restoration could not be verified')
            raise
        logging.info("AutoXY owner-supervised postprint addon installed: default OFF")

    def _idle(self):
        if self.printer.get_state_message()[1]!='ready':
            return False
        stats=self.gate.sts('print_stats')
        vs=self.printer.lookup_object('virtual_sdcard').get_status(
            self.reactor.monotonic())
        return (stats.get('state') in ('standby','complete','cancelled','error')
                and vs.get('is_active') is False
                and not self.gate.busy and not self._handoff.busy
                and not self.gate.sts('gcode_macro _VAOC').get('is_started')
                and not self.gate.flag('auto_xy_v2_fault')
                and not self.gate.flag('auto_xy_v2_in_progress'))

    def cmd_next_on(self,gcmd):
        if not self.enabled or not self._hook_installed:
            raise gcmd.error('Postprint supervised extension not installed/armed')
        if gcmd.get_int('ACK',0,minval=0,maxval=1)!=1:
            raise gcmd.error('Must explicitly acknowledge safe mechanical path for ONE selected print: ACK=1')
        try:
            self.session.arm_next(
                printer_idle=self._idle(),
                protected_recovery_pending=bool(
                    getattr(self.gate,'_protected_session',None)
                    and getattr(self.gate,'_protected_session',{}).get(
                        'phase') in ('RETRY_REQUIRED','MANUAL_REQUIRED','MANUAL_AUTHORIZED')),
                supervised_operator_clearance_ack=True)
        except Exception as exc:
            raise gcmd.error('Postprint cannot arm: '+str(exc))
        self._next_print_refused=''
        gcmd.respond_info('AutoXY POSTPRINT ARMED for exactly the NEXT print. '
            'You accept the mechanical clearance of the finished part along '
            'the full VAOC XY and Z path. Independent two-tool only; no offsets will be written.')

    def cmd_next_off(self,gcmd):
        self.session.off()
        if self.session.status()['active']:
            self.session.abandon('OPERATOR_DISABLED_POSTPRINT')
        # Keep a sealed generated-file ending valid for native END_PRINT
        # even when an active operator chooses to skip the diagnostic.
        gcmd.respond_info('AutoXY postprint OFF; any next/active diagnostic disabled. '
                          'Normal printed file and RatOS end sequence remain unchanged.')

    def cmd_status(self,gcmd):
        item=self.get_status(self.reactor.monotonic())
        gcmd.respond_info(
            'AutoXY POSTPRINT: enabled=%s hook=%s cancel_guard=%s next=%s '
            'one-print-clearance-ack=%s active=%s last=%s %s'%(
                item['enabled'],item['hook_installed'],
                item['cancel_entry_guard_healthy'],
                item['next_print_armed'],
                item['owner_mechanical_clearance_ack'],
                item['active_postprint_session'],
                item['last_result'],
                self._next_print_refused[:120]))

    def wants_next_print(self):
        return bool(self.enabled and self._hook_installed and
                    self.session.status()['next_print_armed'])

    def consume_ineligible_print(self,why):
        if self.session.status()['next_print_armed']:
            self.session.off()
            self._last_result={'status':'SKIPPED','reason':why}
            self._next_print_refused=why

    def accept_prepared_print(self,*,stage_name,output_sha256,seal,
                              fingerprint,original):
        require(self.wants_next_print(),'Owner never armed NEXT postprint')
        require(isinstance(stage_name,str) and _NAME.fullmatch(stage_name)
                and isinstance(output_sha256,str) and _SHA.fullmatch(output_sha256),
                'Unsafe prepared file identity')
        require(seal.get('stage_name')==stage_name
                and seal.get('final_postprint_sha256')==output_sha256
                and isinstance(seal.get('postprint_terminal_nonce'),str)
                and _SHA.fullmatch(seal['postprint_terminal_nonce'])
                and list(seal.get('verified_fingerprint',[]))==list(fingerprint),
                'Unverified generated file success terminal')
        self._prepared={
            'filename':stage_name,'sha':output_sha256,
            'nonce':seal['postprint_terminal_nonce'],
            'fingerprint':list(fingerprint),'original':original,
        }

    def begin_native_sd_open(self,filename):
        # Called ONLY by the trusted RC16 coordinator immediately around
        # its one-use native virtual-SD open. Not exposed as G-code.
        require(self._prepared is not None and
                self._prepared['filename']==filename and
                self._expected_sd_open is None and
                self._handoff is not None and self._handoff.busy and
                self._hook_installed,
                'Unsafe postprint SD-open reset exception requested')
        self._expected_sd_open=filename
        self._expected_sd_open_reset_seen=False

    def end_native_sd_open(self):
        # Never leave a reset exemption active once native SD returns.
        self._expected_sd_open=None
        self._expected_sd_open_reset_seen=False

    def discard_unselected_print(self,why):
        self.end_native_sd_open()
        self.session.off()
        self._clear(why)
        self._last_result={'status':'NOT_RUN','reason':why}

    def cmd_verified_start(self,gcmd):
        """Only trusted AutoXY FINISH_GATE can bind the fresh alignment."""
        result=self._native_finish(gcmd)
        prepared=self._prepared
        if not prepared:return result
        try:
            gate=self.gate
            printjob=gate._protected_session
            require(isinstance(printjob,dict)
                    and printjob.get('phase')=='FINISHING'
                    and not printjob.get('invalid')
                    and printjob.get('filename')==prepared['filename'],
                    'Different protected job at calibrated gate completion')
            require(gate.report.get('status') in (
                'CALIBRATED_AND_VAOC_EXITED',
                'MEASURE_ONLY_VERIFIED_AND_VAOC_EXITED'),
                'No fresh verified camera baseline for prepared file')
            require(printjob.get('motor_signature') is not None
                    and gate._motion_motor_signature()==printjob['motor_signature'],
                    'Freshly verified physical stepper signature unavailable')
            self._start_motor_signature=printjob['motor_signature']
            self._start_epoch='start-%0.6f'%printjob['started']
            temps={'bed':float(gate.sts('heater_bed')['temperature']),
                   't0':float(gate.sts('extruder')['temperature']),
                   't1':float(gate.sts('extruder1')['temperature'])}
            bound=self.session.begin(
                file_sha256=prepared['sha'],
                mode='INDEPENDENT',
                toolshifts=max(1,int(gate.pending_toolshifts or 1)),
                print_start_verified=True,
                baseline_xy_mm=gate.report['final_error_mm'],
                source='protected_virtual_sd',
                initial_offsets=gate.offsets()[:2],
                homing_epoch=self._start_epoch,
                initial_temperature=temps,
                marker_nonce=prepared['nonce'])
            require(bound.get('armed') is True
                    and bound.get('required_terminal_nonce')==prepared['nonce'],
                    'One-print optical diagnostic was not armed at verified print start')
            self.origin.bind(
                nonce=prepared['nonce'],file_sha256=prepared['sha'],
                filename=prepared['filename'],
                source_verified=True,owner_armed=True,fresh_auto_alignment=True)
            gcmd.respond_info('AutoXY POSTPRINT: fresh XY baseline bound; '
                              'supervised end verification queued for this file only.')
        except Exception as exc:
            # The normal protected PRINT has already passed camera verification
            # but has NOT yet left its guarded start phase. If the additional
            # opt-in checker cannot bind, refuse the file before printing.
            self.session.abandon('POSTPRINT_BIND_FAILED')
            raise gcmd.error('AutoXY postprint start binding failed; '
                             'print not authorized: '+str(exc))
        return result

    def _live_selected(self):
        prep=self._prepared
        require(prep is not None,'No sealed source file selected')
        now=self.reactor.monotonic()
        stats=self.gate.sts('print_stats')
        sd=self.printer.lookup_object('virtual_sdcard').get_status(now)
        require(stats.get('state')=='printing'
                and stats.get('filename')==prep['filename']
                and sd.get('is_active') is True,
                'Virtual-SD origin switched or was cancelled')
        path=str(sd.get('file_path') or '')
        require(Path(path).name==prep['filename'],
                'Actual virtual SD source path changed')
        pos=sd.get('file_position')
        total=sd.get('file_size')
        require(type(pos) is int and type(total) is int
                and total>0 and 0<=total-pos<=1024,
                'Not executing the verified terminal 1024 bytes of protected file')
        require(self.gate._protected_session is not None
                and self.gate._protected_session.get('phase')=='FINISHING'
                and self.gate._protected_session.get('filename')==prep['filename'],
                'Original guarded print-start session lost')
        return sd

    def _origin_guard(self):
        require(self._hook_installed and
                self._cancel_interceptor is not None and
                self._cancel_interceptor.healthy(),
                'Early CANCEL_PRINT invalidation interposer was replaced')
        require(self._end_active and self.origin._in_success_end
                and not self.origin._cancel_requested,
                'Not inside authenticated protected-file successful END_PRINT')
        self._live_selected()
        gate=self.gate
        require(not gate.flag('auto_xy_v2_fault') and
                not gate.flag('auto_xy_v2_in_progress'),
                'AutoXY failure marker became active')
        require(self._start_motor_signature is not None
                and gate._motion_motor_signature()==self._start_motor_signature
                and not gate._vision_session_invalid,
                'Motor state/rehome invalidated original physical alignment')
        require(tuple(gate.offsets())==tuple(
                gate.report.get('final_offsets',gate.offsets()))
                if gate.report.get('mode')=='PRINT' else True,
                'Original verified saved offsets changed')
        return {'passed_origin_and_system_guards':True,
                'cancel_requested':False}

    def _snapshot(self):
        self._origin_guard()
        gate=self.gate
        active=self.session._active
        require(active is not None,'Postprint session was disabled')
        signature=gate._motion_motor_signature()
        temp_ok=True
        try:gate.check_camera_temps()
        except Exception:temp_ok=False
        return {
            'file_sha256':self._prepared['sha'],
            'status':'printing',
            'sd_active':True,
            'motors_enabled':(signature==self._start_motor_signature),
            'homing_epoch':self._start_epoch,
            'current_offsets':gate.offsets()[:2],
            'vaoc_active':bool(
                gate.sts('gcode_macro _VAOC').get('is_started')),
            'autoxy_fault':bool(
                gate.flag('auto_xy_v2_fault') or
                gate.flag('auto_xy_v2_in_progress')),
            'travel_clearance_receipt':{
                'owner_acknowledged_before_start':
                    bool(active.get('supervised_owner_clearance_ack')),
                'owner_supervised_test':True,
                'print_session_generation':active['generation'],
            },
            'camera_temperature_safe':temp_ok,
            'camera_identity_verified':bool(gate._commission_data),
        }

    def _cool_down_without_heat(self,until):
        # Native END_PRINT has already TURN_OFF_HEATERS and performed final
        # retract/Z lift at this hook. NO M104/heater writes may occur here.
        while self.reactor.monotonic()<until:
            self._origin_guard()
            if self.gate.sts('extruder')['target']>0.5 or self.gate.sts('extruder1')['target']>0.5:
                raise PostprintRefusal('Native END_PRINT has not turned off both nozzle heaters')
            try:
                self.gate.check_camera_temps()
                return True
            except Exception:
                pass
            self.reactor.pause(min(until,self.reactor.monotonic()+.5))
        raise PostprintRefusal('Postprint camera temperature did not become safe before bounded cooling timeout')

    def cmd_end_hook(self,gcmd):
        # Preserve the actual existing native user hook, whether empty or
        # subsequently configured. Never silently replace behavior.
        self._native_hook(gcmd)
        if not self._end_active or not self.session.status()['active']:
            return
        began=self.reactor.monotonic()
        try:
            self._origin_guard()
            cooling_budget=min(self.cooling_wait_seconds,
                               self.max_end_seconds-35.)
            self._cool_down_without_heat(began+cooling_budget)
            self._origin_guard()
            def observer(gate,cmd,guard):
                remaining=self.max_end_seconds-(
                    self.reactor.monotonic()-began)
                require(remaining>=30.,
                        'No postprint watchdog budget remaining after cooling')
                return execute_two_postprint_measurements(
                    gate,cmd,guard,max_seconds=min(300.,remaining))
            result=perform_postprint_diagnostic(
                gate=self.gate,session=self.session,
                origin_readonly=self._origin_guard,
                snapshot=self._snapshot,gcmd=gcmd,observer=observer)
        except Exception as exc:
            self.session.abandon('POSTPRINT_NOT_RUN')
            result={'status':'NOT_RUN',
                    'reason':str(exc)[:250],
                    'normal_end_print_must_continue':True,
                    'saved_offsets_modified':'UNVERIFIED_AFTER_FAULT'}
            try:
                gcmd.respond_info('AutoXY POSTPRINT NOT RUN: %s. Ordinary RatOS END_PRINT continues.'%
                                  str(exc)[:180])
            except Exception:
                logging.exception('Postprint optional diagnostic console notification failed')
        self._last_result=result

    def cmd_success_end(self,gcmd):
        prep=self._prepared
        if not self.enabled or not self._hook_installed:
            raise gcmd.error('Postprint wrapper unavailable; use CANCEL_PRINT to safely end this failed file')
        token=gcmd.get('TOKEN','')
        # Authenticity is checked against both exact file and near-terminal
        # virtual-SD execution position; never authorize console injection
        # early in a file just by copying a visible 64-hex marker.
        try:
            require(prep is not None and isinstance(token,str)
                    and token==prep['nonce'],
                    'Untrusted/stale postprint success token')
            self._live_selected()
            # The separate PostPrintSession guards its final measurement
            # behind a witnessed success marker. The original beta never
            # called witness_final_marker(), so all real measurements would
            # have reported NOT_RUN even on an authenticated print ending.
            # Witness only after the existing generated-file/nonce/terminal
            # guard; never let native CANCEL_PRINT mark success.
            if self.origin._bound is not None and self.session.status()['active']:
                self.session.witness_final_marker(
                    nonce=token,
                    file_sha256=prep['sha'],
                    from_trusted_processed_file=True)
        except Exception as exc:
            raise gcmd.error('Untrusted postprint completion command rejected: '+str(exc))
        self._end_active=True
        try:
            if self.origin._bound is None:
                # Example: owner turned OFF the already sealed print, or
                # print-start verification chose no diagnostic.
                self._last_result={'status':'NOT_RUN',
                                   'reason':'No trusted fresh alignment session'}
                self.gcode.run_script_from_command('END_PRINT')
            else:
                try:
                    self.origin.run_success_end(
                        nonce=token,file_sha256=prep['sha'],
                        filename=prep['filename'],
                        from_sd_file=True,status='printing',
                        native_end_print=lambda:self.gcode.run_script_from_command(
                            'END_PRINT'))
                except EndOriginRefused:
                    # Sealed file was legitimately executing terminal END
                    # but diagnostic origin was invalidated by homing, motor
                    # disable or an unavailable start hook. Never prevent
                    # normal RatOS shutdown for that reason.
                    self.session.abandon('SUCCESS_ORIGIN_NOT_TRUSTED')
                    self._last_result={'status':'NOT_RUN',
                        'reason':'Unverified diagnostic scope; native END_PRINT only'}
                    self.gcode.run_script_from_command('END_PRINT')
        finally:
            self._end_active=False
            self._prepared=None
            self._start_epoch=None
            self._start_motor_signature=None


def load_config(config):
    return AutoXYPostprintRC16(config)
