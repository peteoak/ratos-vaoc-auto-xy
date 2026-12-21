#!/usr/bin/env python3
"""Offline-only replay of four privately captured RC16 nozzle camera frames.

NO SSH, printer connection, live camera access, moves, config changes, saved
offset changes, or continuation of a held print. A positive match is an
untrusted advisory-only geometry hypothesis, NOT nozzle commissioning.

The adjacent replay.json declares the four original backlash poses and
timestamps. Its contents are provided by an operator, NOT independently
verified against Klipper; never use replay output for print authorization.
"""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from auto_xy_bootstrap_image_evidence_rc16 import (
    EvidenceRefused, replay_from_file,
)
from auto_xy_bootstrap_repeat_homing_rc16 import compare_two_rehomed_manifests

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest',required=True,
                        help='Private local four-frame replay JSON (no printer URL)')
    parser.add_argument('--repeat-manifest',
                        help='Optional second declared fresh-home four-image manifest')
    parser.add_argument('--output',help='Optional new report path, created exclusively')
    args=parser.parse_args(argv)
    try:
        if args.repeat_manifest:
            report=compare_two_rehomed_manifests(
                Path(args.manifest),Path(args.repeat_manifest))
        else:
            report=replay_from_file(Path(args.manifest))
        print(json.dumps(report,indent=2,sort_keys=True))
        if args.output:
            path=Path(args.output)
            with path.open('x',encoding='utf-8') as fp:
                json.dump(report,fp,indent=2,sort_keys=True)
                fp.write('\n')
        if args.repeat_manifest:
            return 0 if report['status']=='PROVISIONAL_REPEATABLE_IMAGE_SHIFT_NEEDS_REAL_HOMING_EVIDENCE' else 2
        return 0 if report['motion_correspondence']=='PROVISIONAL_UNTRUSTED_POSES' else 2
    except (EvidenceRefused,OSError,ValueError,TypeError) as exc:
        print('REFUSED:',str(exc),file=sys.stderr)
        return 2


if __name__=='__main__':
    raise SystemExit(main())
