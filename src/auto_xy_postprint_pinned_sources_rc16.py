"""RC16 immutable source-manifest acceptance for source-only installer staging.

This is a PURE buffer validator: no URL fetch, service restart, file write,
G-code, nozzle movement or printer access. A future frontend must retrieve
bytes from EXACT immutable GitHub paths and pass them here. Hash the Git
blob envelope as well as the exact approved path map. No mutable branch,
unpinned filename or local user-supplied SHA set is accepted.

This staged revision contains only the 10 modules/config from the merged
offline-reviewed PR47; do not conflate that source candidate with a
printer-verified release or a complete installable CLI.
"""
import hashlib

SOURCE_REV='d6dad9f5858a8aa5e8b09a95ffbf5079a670621b'
SOURCE_REPO='peteoak/ratos-vaoc-auto-xy'
# Immutable source path => (reviewed on-Pi relative destination, Git blob SHA1)
SOURCES={
    'src/auto_xy_ratos_handoff_rc16_postprint.py':(
        'klipper/auto_xy_ratos_handoff_rc16.py',
        'd073b459a14388629894437516516c408052b640'),
    'src/tools/rc16_prepare_worker_postprint.py':(
        'workers/rc16_prepare_worker.py',
        'f6aaa1d0ac57fe0c9f6cbea9c32612d822fc73bb'),
    'src/tools/rc16_postprint_terminal_lab.py':(
        'workers/rc16_postprint_terminal_lab.py',
        '1f0b36319d5dea4695f4b1789f481b1363bee6a8'),
    'src/auto_xy_postprint_rc16.py':(
        'klipper/auto_xy_postprint_rc16.py',
        '5d53d135e5e08ae70100f2b23ec03c51876de675'),
    'src/auto_xy_postprint_rc16_supervised.py':(
        'klipper/auto_xy_postprint_rc16_supervised.py',
        'd4cc9eba28c8102618726eeeaf4ebef23c980bdc'),
    'src/auto_xy_postprint_end_origin_rc16_lab.py':(
        'klipper/auto_xy_postprint_end_origin_rc16_lab.py',
        '6406f9591d85ece5a35d0c2ba69ae74535e97084'),
    'src/auto_xy_postprint_cancel_interceptor_rc16_lab.py':(
        'klipper/auto_xy_postprint_cancel_interceptor_rc16_lab.py',
        'cc2d778baa15a820e03063d80d80b7f628d83216'),
    'src/auto_xy_postprint_measure_rc16_lab.py':(
        'klipper/auto_xy_postprint_measure_rc16_lab.py',
        'dca6cceda8edd9738af53bb4c668c416d4eb2bca'),
    'src/auto_xy_postprint_supervised_rc16_lab.py':(
        'klipper/auto_xy_postprint_supervised_rc16_lab.py',
        'bb01891fe78e4784225455b5874d597926d5737f'),
    'config/auto_xy_postprint_rc16.cfg':(
        'config/auto_xy_postprint_rc16.cfg',
        'c3ec4681025933e4696c77db4e0d097538142916'),
}
MAX_BYTES=3*1024*1024


class SourcePinRefused(ValueError):
    pass


def _git_blob(data):
    return hashlib.sha1(b'blob '+str(len(data)).encode('ascii')+
                        b'\0'+data).hexdigest()


def validate_snapshot(raw_source_files):
    """Accept only 10 exact path-keyed buffers, return dest/SHA256 maps.

    These dictionaries may be used with the PR47 file adapter but MUST
    not serve as authorization to write files or invoke a restart.
    """
    if (not isinstance(raw_source_files,dict) or
            set(raw_source_files)!=set(SOURCES)):
        raise SourcePinRefused('UNREVIEWED_SOURCE_PATH_SET')
    payload={}
    digests={}
    for path,(dest,expected_blob) in SOURCES.items():
        raw=raw_source_files[path]
        if (not isinstance(raw,bytes) or len(raw)>MAX_BYTES or
                _git_blob(raw)!=expected_blob):
            raise SourcePinRefused('PINNED_SOURCE_BLOB_MISMATCH')
        if dest in payload:
            raise SourcePinRefused('DUPLICATE_INSTALL_DESTINATION')
        payload[dest]=raw
        digests[dest]=hashlib.sha256(raw).hexdigest()
    return payload,digests


def immutable_source_urls():
    """Return source URIs only, never fetch or execute downloaded content."""
    return {
        path:'https://raw.githubusercontent.com/'+SOURCE_REPO+
             '/'+SOURCE_REV+'/'+path
        for path in SOURCES
    }
