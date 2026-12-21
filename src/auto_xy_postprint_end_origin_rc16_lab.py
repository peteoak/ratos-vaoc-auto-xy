"""Offline RC16 end-origin proof for an explicitly opted-in protected file.

Owner-facing Klipper adapter will eventually bind a one-use digest+nonce when
the *verified prepared G-code* is opened for an independently calibrated print.
Unlike calling END_PRINT from CANCEL_PRINT, an explicit private success-end
command occurs only in the generated file's terminal G-code command. The
real RatOS END_PRINT is always invoked and never swallowed by diagnostics.

This module only manages provenance. It has no Klipper hook installation,
camera control or print authorization. Async cancellation occurring DURING
the END_PRINT macro must be separately intercepted at its entry; otherwise
a racing CANCEL_PRINT may imitate the hook even while success-origin is set.
"""
import hmac
import re

SHA256 = re.compile(r'^[0-9a-f]{64}$')


class EndOriginRefused(ValueError):
    pass


def require(test, message):
    if not test:
        raise EndOriginRefused(message)


class PostPrintEndOrigin:
    def __init__(self):
        self._bound = None
        self._in_success_end = False
        self._cancel_requested = False
        self._end_origin_consumed = False
        self._last_status = "NOT_ARMED"

    def bind(self, *, nonce, file_sha256, filename, source_verified,
             owner_armed, fresh_auto_alignment):
        require(self._bound is None and not self._in_success_end,
                "An earlier protected file remains bound")
        require(source_verified is True and owner_armed is True
                and fresh_auto_alignment is True,
                "Trusted one-use opted-in protected print required")
        require(isinstance(nonce,str) and SHA256.fullmatch(nonce)
                and isinstance(file_sha256,str) and SHA256.fullmatch(file_sha256),
                "Invalid verified G-code nonce or SHA")
        require(isinstance(filename,str) and filename.startswith('__AutoXY_RC16_')
                and filename.endswith('.gcode'),
                "Only original-source-verified generated file can be bound")
        self._bound=(nonce,file_sha256,filename)
        self._end_origin_consumed=False
        self._cancel_requested=False
        self._last_status="BOUND"

    def cancel(self):
        """Must be called BEFORE the native CANCEL_PRINT enters END_PRINT."""
        self._cancel_requested=True
        self._bound=None
        self._last_status="CANCEL_REQUESTED"

    def invalidate(self, reason="RESET_OR_REHOME"):
        self._bound=None
        self._cancel_requested=True
        self._last_status=reason

    def enter_success_end(self, *, nonce, file_sha256, filename, from_sd_file,
                          status, native_end_print):
        """Wrap the original RatOS END_PRINT; always invoke it exactly once.

        The hook may run only during this explicit call and after the adapter
        proves the same file is still executing. CANCEL_PRINT calls original
        END_PRINT directly and cannot create this scope by itself.
        """
        require(callable(native_end_print),"Native END_PRINT callable missing")
        accepted=False
        error=None
        try:
            bound=self._bound
            if (bound is None or self._end_origin_consumed
                    or self._cancel_requested or self._in_success_end
                    or from_sd_file is not True or status != "printing"):
                error="Missing trustworthy selected-file success-end context"
            elif not (isinstance(nonce,str) and isinstance(file_sha256,str)
                    and isinstance(filename,str)
                    and hmac.compare_digest(nonce,bound[0])
                    and hmac.compare_digest(file_sha256,bound[1])
                    and filename==bound[2]):
                error="Protected terminal token or selected file identity changed"
            else:
                accepted=True
                self._in_success_end=True
                self._end_origin_consumed=True
                self._last_status="AUTHENTICATED_ORIGIN_FOR_END_HOOK"
                # The scope remains active solely while calling native END_PRINT;
                # it expires even if native macro / diagnostics raises.
            return accepted
        finally:
            # This function deliberately defers actual END_PRINT execution to
            # the wrapper method below to keep a tightly controlled scope.
            pass

    def run_success_end(self, *, nonce, file_sha256, filename, from_sd_file,
                        status, native_end_print):
        accepted=False
        reason=None
        try:
            accepted=self.enter_success_end(
                nonce=nonce,file_sha256=file_sha256,filename=filename,
                from_sd_file=from_sd_file,status=status,
                native_end_print=native_end_print)
            if not accepted:
                reason="Untrusted success-end marker; native END_PRINT will continue"
            return {"eligible_for_diagnostic_hook":accepted,
                    "reason":reason,
                    "native_end_print_called":True}
        finally:
            try:
                native_end_print()
            finally:
                self._in_success_end=False
                self._bound=None
                self._last_status=("COMPLETION_END_CALLED" if accepted
                                   else "UNTRUSTED_END_FINISHED")

    def hook_readonly(self, *, cancellation_invalidation_confirmed,
                      still_same_file, motors_enabled, vaoc_inactive,
                      no_latched_fault):
        """Display-only gate. Never permits movement by itself."""
        permitted=(self._in_success_end and self._end_origin_consumed
                   and not self._cancel_requested
                   and cancellation_invalidation_confirmed is True
                   and still_same_file is True
                   and motors_enabled is True
                   and vaoc_inactive is True
                   and no_latched_fault is True)
        return {
            "success_end_origin_present":self._in_success_end,
            "cancel_requested":self._cancel_requested,
            "passed_origin_and_system_guards":permitted,
            "hardware_motion_authorized":False,
            "cancellation_entry_interceptor_required":True,
        }

    def status(self):
        return self._last_status
