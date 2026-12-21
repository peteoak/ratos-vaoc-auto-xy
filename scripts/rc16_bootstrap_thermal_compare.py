#!/usr/bin/env python3
"""Offline-only RC16 thermal-plateau nozzle image-shift comparison.

Requires 2 fresh physical endstop homes x 4 images x 2 declared thermal
plateaus for T0, optionally the same for T1. Neither actual homing nor
camera identity is cryptographically authenticated by a local manifest.

NO printer commands, offsets, camera HTTP, SSH or G-code print authorization.
"""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from auto_xy_bootstrap_thermal_analysis_rc16 import compare_thermal_plateaus
from auto_xy_bootstrap_image_evidence_rc16 import EvidenceRefused


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    for tool in ('t0','t1'):
        for condition in ('cold_a','cold_b','hot_a','hot_b'):
            parser.add_argument('--'+tool+'-'+condition.replace('_','-'),
                                required=tool=='t0',
                                help='Private four-image replay.json for '+tool+' '+condition)
    parser.add_argument('--output',help='Optional NEW report JSON; never overwritten')
    args=parser.parse_args(argv)
    fields=vars(args)
    kwargs={}
    for tool in ('t0','t1'):
        row={condition:fields[tool+'_'+condition]
             for condition in ('cold_a','cold_b','hot_a','hot_b')}
        if any(row.values()):
            if not all(row.values()):
                parser.error(tool+' requires all four manifests or none')
            kwargs[tool]={k:Path(v) for k,v in row.items()}
    try:
        result=compare_thermal_plateaus(**kwargs)
        print(json.dumps(result,indent=2,sort_keys=True))
        if args.output:
            with Path(args.output).open('x',encoding='utf-8') as out:
                json.dump(result,out,sort_keys=True,indent=2)
                out.write('\n')
        return 0
    except (EvidenceRefused,OSError,ValueError,TypeError,KeyError,UnicodeError) as exc:
        print('REFUSED:',str(exc),file=sys.stderr)
        return 2


if __name__=='__main__':
    raise SystemExit(main())
