"""RC16 optional owner-only RatOS user END_PRINT hook (source reviewed).

RatOS 2.1 calls _USER_END_PRINT_PARK AFTER heaters off, retraction and
safe z-hop, but BEFORE _END_PRINT_PARK and the unconditional IDEX M84.
Observe only that original empty user hook; never redefine END_PRINT,
CANCEL_PRINT or any factory RatOS macro, and do not edit printer.cfg.

Fail closed if the hook has user code or a handler was replaced.  The
normal original handler executes exactly once and after that a one-use
optional final camera callback MAY run, subject to separate source/nonce/
owner/motor/safe travel qualification. A callback error must never swallow
native RatOS END_PRINT or its later IDEX motor shutdown.
"""
import logging

class EndHookRefused(ValueError):
    pass

class OwnerEndParkInterceptor:
    NAME='_USER_END_PRINT_PARK'
    def __init__(self,dispatch,printer,on_end):
        if not callable(on_end):
            raise EndHookRefused('No optional END_PRINT hook observer')
        self.dispatch=dispatch
        self.printer=printer
        self.on_end=on_end
        self.original=None
        self.wrapper=None
        self.failed=False

    def healthy(self):
        ready=getattr(self.dispatch,'ready_gcode_handlers',None)
        handlers=getattr(self.dispatch,'gcode_handlers',None)
        return (self.wrapper is not None and not self.failed and
                isinstance(ready,dict) and handlers is ready and
                ready.get(self.NAME) is self.wrapper)

    def install(self):
        if self.wrapper is not None:
            raise EndHookRefused('END_PRINT owner hook already installed')
        ready=getattr(self.dispatch,'ready_gcode_handlers',None)
        handlers=getattr(self.dispatch,'gcode_handlers',None)
        if not isinstance(ready,dict) or handlers is not ready:
            raise EndHookRefused('Unknown Klipper G-Code handler layout')
        original=ready.get(self.NAME)
        if not callable(original):
            raise EndHookRefused('Original RatOS user end-park hook unavailable')
        configfile=self.printer.lookup_object('configfile')
        original_cfg=configfile.get_status(0).get('config',{}).get(
            'gcode_macro '+self.NAME,{})
        gcode=original_cfg.get('gcode') if isinstance(original_cfg,dict) else None
        if not isinstance(gcode,str) or gcode.strip():
            raise EndHookRefused(
                'Owner-defined END_PRINT park hook is not empty; refusing replacement')
        self.failed=False
        def wrapper(gcmd):
            # Preserve user/native hook, even when optional diagnostic fails.
            # The source audited original is empty, but we still chain it
            # exactly once for original RatOS hook ownership compatibility.
            original(gcmd)
            try:
                return self.on_end(gcmd)
            except Exception:
                self.failed=True
                logging.exception('Optional postprint observer failed inside'
                                  ' RatOS user hook; original END_PRINT continues')
                return None
        self.original=original
        self.wrapper=wrapper
        ready[self.NAME]=wrapper
        if not self.healthy():
            ready[self.NAME]=original
            self.original=None
            self.wrapper=None
            raise EndHookRefused('RatOS user hook registration not verified')
        return True

    def uninstall(self):
        if self.wrapper is None:return False
        ready=getattr(self.dispatch,'ready_gcode_handlers',None)
        handlers=getattr(self.dispatch,'gcode_handlers',None)
        if not isinstance(ready,dict) or handlers is not ready or (
                ready.get(self.NAME) is not self.wrapper):
            raise EndHookRefused('Original RatOS END_PRINT hook overwritten')
        ready[self.NAME]=self.original
        self.original=None
        self.wrapper=None
        return True
