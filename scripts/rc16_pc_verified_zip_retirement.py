#!/usr/bin/env python3
"""Use the independently verified Windows archive to check/retire two exact Pi ZIPs.

No PC archive is uploaded; only a bounded SHA256/size proof is sent through
SSH stdin. The printer verifies its two originals before any gated removal.
"""
import argparse
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('rc16_pc_network_backup', HERE/'rc16_pc_network_backup.py')
if not spec or not spec.loader:
    raise SystemExit('Missing matching rc16_pc_network_backup.py')
backup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backup)

TARGETS = {
    'config-20261023-183344.zip': 1281689218,
    'config-20261023-182815.zip': 640865812,
}
REMOTE = '/home/pi/AutoXY_Historical_Archive_Tool/rc16_retire_archived_config_zips.py'
PHRASE = 'RETIRE TWO VERIFIED CONFIG ZIPS'


class Refuse(RuntimeError):
    pass


def require(ok, why):
    if not ok:
        raise Refuse(why)


def pc_proof(folder):
    folder = Path(folder)
    require(folder.is_dir() and not folder.is_symlink(), 'Unsafe PC archive directory')
    # Do not trust a receipt alone: rehash and recheck every member in all
    # four independent PC archives on each check/retire operation.
    backup.verify_local(folder)
    manifest = folder/'retained-config-zips.manifest.json'
    require(manifest.is_file() and not manifest.is_symlink()
            and manifest.stat().st_size < 15 * 1024 * 1024,
            'Missing/unsafe verified config ZIP inventory')
    snapshot = json.loads(manifest.read_text(encoding='utf-8'))
    require(snapshot.get('group') == 'retained-config-zips'
            and isinstance(snapshot.get('entries'), dict), 'Unexpected archived group')
    files = {}
    for name, length in TARGETS.items():
        entry = snapshot['entries'].get('printer_data/config/'+name)
        require(isinstance(entry, dict) and entry.get('kind') == 'file'
                and entry.get('size') == length
                and isinstance(entry.get('sha256'), str)
                and re.fullmatch(r'[a-f0-9]{64}', entry['sha256']),
                'PC archive lacks exact original: '+name)
        files[name] = {'bytes': length, 'sha256': entry['sha256']}
    return {'schema': 1, 'policy': 'verified-PC-four-group-archive', 'files': files}


def remote_action(host, user, proof, action, run=subprocess.run):
    require(action in ('check','retire'), 'Unknown action')
    require(re.fullmatch(r'[A-Za-z0-9_.-]+',host or '')
            and re.fullmatch(r'[A-Za-z0-9_-]+',user or ''),
            'Invalid SSH target')
    command = ['ssh','-T','-o','StrictHostKeyChecking=yes',
               '-o','ServerAliveInterval=20','-o','ServerAliveCountMax=6',
               user+'@'+host, 'python3 -B '+REMOTE+' '+action]
    result = run(command, input=json.dumps(proof,sort_keys=True).encode()+b'\n',
                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if result.stdout:
        print(result.stdout.decode('utf-8',errors='replace'))
    if result.returncode:
        if result.stderr:
            print(result.stderr.decode('utf-8',errors='replace')[-1500:],file=sys.stderr)
        raise Refuse('Printer declined '+action+'; do not force removal')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('check','retire'))
    parser.add_argument('--archive-dir',required=True)
    parser.add_argument('--host',required=True)
    parser.add_argument('--user',default='pi')
    args = parser.parse_args(argv)
    try:
        proof = pc_proof(Path(args.archive_dir))
        if args.action == 'retire':
            print('Retirement affects EXACTLY two archived October config ZIPs: 1,922,555,030 bytes')
            print('A second independent PC backup is recommended before deleting the Pi originals.')
            require(input('Type '+PHRASE+' to proceed: ') == PHRASE,
                    'Operator did not confirm irreversible retirement')
        remote_action(args.host,args.user,proof,args.action)
        return 0
    except (Refuse,OSError,ValueError,KeyError,TypeError,EOFError) as exc:
        print('REFUSED:',exc,file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
