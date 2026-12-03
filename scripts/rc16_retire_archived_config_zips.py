#!/usr/bin/env python3
"""Retire only two exact independently archived October 23 config ZIPs.

No wildcard cleanup. Requires PC-created verified four-group archive proof,
an idle/unloaded guarded RC16 printer and a persistent retirement receipt.
"""
import argparse
import hashlib
import json
import os
import re
import stat
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen

HOME = Path('/home/pi')
CONFIG_REL = 'printer_data/config'
ROLLBACK_REL = 'auto_xy/rollbacks'
EXPECTED = {
    'config-20261023-183344.zip': 1281689218,
    'config-20261023-182815.zip': 640865812,
}
INFO = 'http://127.0.0.1:7125/printer/info'
STATUS = ('http://127.0.0.1:7125/printer/objects/query?'
          'print_stats&virtual_sdcard&gcode_macro%20_VAOC&'
          'auto_xy_ratos_handoff_rc16&save_variables&configfile')


class Refuse(RuntimeError):
    pass


def require(ok, why):
    if not ok:
        raise Refuse(why)


def load_proof(raw):
    require(len(raw) <= 4096, 'Oversized PC proof')
    data = json.loads(raw)
    require(isinstance(data, dict) and data.get('schema') == 1
            and data.get('policy') == 'verified-PC-four-group-archive'
            and isinstance(data.get('files'), dict)
            and set(data['files']) == set(EXPECTED),
            'Unrecognized/incomplete backup proof')
    for name, size in EXPECTED.items():
        item = data['files'][name]
        require(isinstance(item, dict) and item.get('bytes') == size
                and isinstance(item.get('sha256'), str)
                and re.fullmatch('[a-f0-9]{64}', item['sha256']),
                'Unexpected hash or size for '+name)
    return data


def query(url):
    with urlopen(url, timeout=8) as response:
        data = json.load(response)
    require(isinstance(data, dict) and not data.get('error')
            and isinstance(data.get('result'), dict), 'Moonraker status unavailable')
    return data['result']


def assert_idle():
    require(query(INFO).get('state') == 'ready', 'Klipper not ready')
    status = query(STATUS).get('status', {})
    stats, sd = status.get('print_stats'), status.get('virtual_sdcard')
    vaoc, hand = status.get('gcode_macro _VAOC'), status.get('auto_xy_ratos_handoff_rc16')
    saved, config = status.get('save_variables'), status.get('configfile')
    require(isinstance(stats, dict) and stats.get('state') in ('standby', 'complete', 'cancelled')
            and isinstance(sd, dict) and sd.get('is_active') is False
            and sd.get('file_path') in (None, '')
            and sd.get('filename') in (None, '')
            and isinstance(vaoc, dict) and vaoc.get('is_started') is False
            and isinstance(hand, dict) and hand.get('busy') is False
            and all(hand.get(k) is True for k in
                    ('enabled','armed','sd_api_guarded','resume_api_guarded'))
            and isinstance(saved, dict) and isinstance(saved.get('variables'), dict)
            and all(str(saved['variables'].get(k, 0)).strip().lower()
                    in ('0','0.0','false') for k in
                    ('auto_xy_v2_fault','auto_xy_v2_in_progress','auto_xy_v2_retry_available'))
            and isinstance(config, dict) and isinstance(config.get('settings'), dict)
            and 'auto_xy_ratos_handoff_rc16' in config['settings']
            and 'auto_xy_local_recovery' not in config['settings'],
            'RC16 printer not provably idle/unloaded/guarded; refused')


def inspect(home, name, proof):
    require(name in EXPECTED, 'Unlisted filename')
    root = Path(home)/CONFIG_REL
    require(root.is_dir() and not root.is_symlink(), 'Unsafe config directory')
    path = root/name
    st = path.lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_nlink == 1
            and st.st_size == EXPECTED[name],
            'Original config ZIP missing/unsafe or changed size: '+name)
    ident = lambda x: (x.st_dev,x.st_ino,x.st_size,x.st_mtime_ns,x.st_ctime_ns,x.st_nlink)
    sha = hashlib.sha256()
    fd = os.open(path, os.O_RDONLY | getattr(os,'O_NOFOLLOW',0))
    with os.fdopen(fd,'rb') as source:
        before = os.fstat(source.fileno())
        require(ident(st) == ident(before), 'Original changed before reading')
        for chunk in iter(lambda: source.read(4*1024*1024),b''):
            sha.update(chunk)
        after = os.fstat(source.fileno())
    require(ident(st) == ident(after) == ident(path.lstat()),
            'Original changed while hashing: '+name)
    require(sha.hexdigest() == proof['files'][name]['sha256'],
            'Original differs from independently verified PC archive: '+name)
    return {'name':name,'bytes':st.st_size,'sha256':sha.hexdigest(),
            'dev':st.st_dev,'ino':st.st_ino,
            'mtime_ns':st.st_mtime_ns,'ctime_ns':st.st_ctime_ns}


def preflight(home, proof, safety=assert_idle):
    safety()
    rows = [inspect(home, name, proof) for name in EXPECTED]
    safety()
    return rows


def receipt(home, entries):
    folder = Path(home)/ROLLBACK_REL
    require(folder.is_dir() and not folder.is_symlink(), 'Missing safe rollback directory')
    path = folder/('rc16-archived-config-zip-retirement-'
                   +datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json')
    fd = os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|getattr(os,'O_NOFOLLOW',0),0o600)
    with os.fdopen(fd,'w',encoding='utf-8') as out:
        json.dump({'schema':1,'action':'exact two archived config zips only',
                   'entries':entries,
                   'restore':'Private four-group PC backup retained-config-zips.tar.gz'},
                  out,indent=2)
        out.flush()
        os.fsync(out.fileno())
    return path


def retire(home, proof, safety=assert_idle):
    first = preflight(home, proof, safety)
    require(preflight(home, proof, safety) == first,
            'File changed between guarded preflights')
    record = receipt(home, first)
    deleted = []
    try:
        for row in first:
            safety()
            require(inspect(home, row['name'], proof) == row,
                    'File changed before retirement')
            (Path(home)/CONFIG_REL/row['name']).unlink()
            deleted.append(row['name'])
    except BaseException as exc:
        raise Refuse('Partial/refused retirement; deleted='+repr(deleted)
                     +'; receipt='+str(record)+'; reason='+str(exc)) from exc
    return record, deleted


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('check','retire'))
    args = parser.parse_args(argv)
    try:
        proof = load_proof(sys.stdin.buffer.read(4097))
        if args.action == 'check':
            rows = preflight(HOME, proof)
            print('PRECHECK PASS: verified archive hashes, RC16 guards, idle/unloaded')
            for item in rows:
                print(item['name'],item['bytes'],'bytes, SHA256 MATCH')
            print('Eligible bytes:',sum(x['bytes'] for x in rows))
            print('READ ONLY — NOTHING DELETED')
        else:
            record, rows = retire(HOME, proof)
            print('RETIRED EXACT VERIFIED CONFIG ZIPS:',len(rows))
            print('Bytes reclaimed:',sum(EXPECTED[name] for name in rows))
            print('Receipt:',record)
            print('All other backup ZIPs, macros, offsets and source code retained')
        return 0
    except (Refuse,OSError,ValueError,KeyError,TypeError) as exc:
        print('REFUSED:',exc,file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
