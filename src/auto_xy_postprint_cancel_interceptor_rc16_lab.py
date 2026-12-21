"""RC16 postprint laboratory cancellation-entry interceptor (NOT INSTALLED).

RatOS v2.1 CANCEL_PRINT calls END_PRINT *before* its base cleanup, so observing
printer.print_stats='printing' at the END_PRINT hook is NOT a cancellation
proof. In a separately qualified extension a boundary must invalidate the
postprint session upon CANCEL_PRINT entry, before it invokes native RatOS
CANCEL_PRINT. This experimental layer uses the 2026 Klipper GCodeDispatch
ready-handler table (source-reviewed) and refuses unfamiliar dispatch layout.

It cannot stop G-Code already in motion and never grants movement permission.
Do not install a partially integrated interceptor on a printer without the
version-pinned cancel/end hook and protected-file acceptance checks.
"""


class CancelInterceptorRefused(ValueError):
    pass


class CancelIntentInterceptor:
    def __init__(self, dispatch, on_cancel):
        if not callable(on_cancel):
            raise CancelInterceptorRefused('No cancellation invalidation handler')
        self.dispatch=dispatch
        self.on_cancel=on_cancel
        self.original=None
        self.wrapper=None

    def healthy(self):
        ready=getattr(self.dispatch,'ready_gcode_handlers',None)
        current=getattr(self.dispatch,'gcode_handlers',None)
        return (self.wrapper is not None and isinstance(ready,dict)
                and isinstance(current,dict)
                and ready.get('CANCEL_PRINT') is self.wrapper
                and current.get('CANCEL_PRINT') is self.wrapper)

    def install(self):
        if self.wrapper is not None:
            raise CancelInterceptorRefused('Cancellation guard already installed')
        ready=getattr(self.dispatch,'ready_gcode_handlers',None)
        handlers=getattr(self.dispatch,'gcode_handlers',None)
        if not isinstance(ready,dict) or handlers is not ready:
            raise CancelInterceptorRefused(
                'Klipper dispatch handlers are not the reviewed ready layout')
        native=ready.get('CANCEL_PRINT')
        if not callable(native):
            raise CancelInterceptorRefused('Native RatOS cancellation handler missing')
        # Idempotent atomic dictionary assignment; the original handler
        # remains callable, its G-code macro is not copied or replaced.
        def wrapper(gcmd):
            # Always invalidate FIRST; even an exception cannot let an
            # already-armed diagnostic infer a successful print end.
            try:
                self.on_cancel()
            finally:
                return native(gcmd)
        self.original=native
        self.wrapper=wrapper
        ready['CANCEL_PRINT']=wrapper
        if not self.healthy():
            ready['CANCEL_PRINT']=native
            self.original=None
            self.wrapper=None
            raise CancelInterceptorRefused('Cancel guard registration could not be verified')
        return True

    def uninstall(self):
        if self.wrapper is None:
            return False
        ready=getattr(self.dispatch,'ready_gcode_handlers',None)
        current=getattr(self.dispatch,'gcode_handlers',None)
        if (not isinstance(ready,dict) or current is not ready
                or ready.get('CANCEL_PRINT') is not self.wrapper):
            raise CancelInterceptorRefused(
                'Cancellation handler replaced after installation; do not overwrite it')
        ready['CANCEL_PRINT']=self.original
        self.original=None
        self.wrapper=None
        return True
