#!/usr/bin/env python3
"""Read-only diagnostics for PR40 supervised postprint Klipper service restart.

This script never invokes restart, reload, stop, start, firmware_restart, any
Moonraker POST, G-code or printer file write. It checks the exact noninteractive
service-restart command the 22 Dec installer attempted, without outputting
sudoers details, config contents, command output, credentials or file paths.

The old beta installer remains SUSPENDED until site diagnostics and an exact
source-pinned corrected release pass supervised verification. This script
cannot assert that reinstalling will be safe.
"""
import json
import os
import shutil
import subprocess
import sys

TIMEOUT=6
SERVICE='klipper.service'


def _run_readonly(command):
    try:
        result=subprocess.run(
            command,stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,stderr=subprocess.PIPE,
            timeout=TIMEOUT,check=False)
        return {'executed':True,'return_code':result.returncode}
    except (OSError,subprocess.TimeoutExpired) as exc:
        return {'executed':False,'error_type':type(exc).__name__}


def audit():
    systemctl=shutil.which('systemctl')
    sudo=shutil.which('sudo')
    result={
        'tool':'RC16_POSTPRINT_READ_ONLY_RESTART_CAPABILITY_AUDIT',
        'no_printer_actions_sent':True,
        'service_was_not_restarted':True,
        'config_and_saved_offsets_untouched':True,
        'old_beta_installer_suspended':True,
        'service':SERVICE,
        'systemctl_available':bool(systemctl),
        'sudo_available':bool(sudo),
        'user_is_root':os.geteuid()==0,
        'commands_executed':[],
    }
    if systemctl:
        # Intentionally no --property FragmentPath or log output, which
        # could expose local printer installation data.
        status=_run_readonly([systemctl,'is-active','--quiet',SERVICE])
        loaded=_run_readonly([systemctl,'is-enabled','--quiet',SERVICE])
        result['service_active_query']=status
        result['service_enabled_query']=loaded
        result['commands_executed'].extend([
            'systemctl is-active --quiet klipper.service',
            'systemctl is-enabled --quiet klipper.service'])
    else:
        result['service_active_query']={'executed':False,'reason':'systemctl missing'}
    if sudo and systemctl:
        # Only a policy inquiry; does NOT execute systemctl restart.
        permission=_run_readonly(
            [sudo,'-n','-l',systemctl,'restart','klipper'])
        result['sudo_noninteractive_restart_permission']=permission
        result['commands_executed'].append(
            'sudo -n -l <resolved-systemctl> restart klipper [policy query only]')
    else:
        result['sudo_noninteractive_restart_permission']={
            'executed':False,'reason':'sudo or systemctl not found'}
    result['interpretation']=(
        'A nonzero sudo policy result may explain the prior restart failure, '
        'but does NOT prove that it was the actual cause. This checker cannot '
        'prove that a future Klipper restart will succeed; old installer remains suspended.')
    return result


if __name__=='__main__':
    print(json.dumps(audit(),sort_keys=True,indent=2))
