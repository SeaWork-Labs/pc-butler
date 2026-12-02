#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PC-Butler laptop lid-closed keepalive (Windows only).

Why this file exists
--------------------
On a Windows laptop the default power policy sleeps (or hibernates) the
machine when the lid is closed. Sometimes you want the lid shut - e.g.
the laptop is tucked away, plugged in, and a specific program must keep
running at the lowest possible power draw (a download, a sync agent, a
long build, a local server, ...).

This helper does two targeted things:

1. Flip the "close lid" action to "Do nothing" (LIDACTION = 0) on both
   AC and DC, backing up the previous values so they can be restored.
   This keeps the system ON while the lid is closed.

2. Lower the target process to IDLE priority class and pin it to a
   single CPU core (affinity mask = 1). That is the lightest-touch
   "minimum power" you can apply to one process without touching the
   whole machine's power plan.

It deliberately does NOT throttle the whole system; the request was to
keep ONE program at minimum power, not to slow everything down.

Cross-platform note (documented, not executable here)
-----------------------------------------------------
This host is Windows, so the code path below is Windows-only.
- macOS: `caffeinate -s -w <pid>` keeps the system awake while a pid is
  alive; `renice 20 -p <pid>` sets lowest scheduling priority. Lid-close
  sleep on macOS is hardware-driven (clamshell); `caffeinate` stops idle
  sleep but not always lid-close sleep without an external display.
- iPad/iPadOS: no lid, no OS-level process keepalive for arbitrary apps;
  background execution is app-managed. Not applicable.

Usage
-----
  lid_keepalive.py detect                         # OS / laptop / battery info
  lid_keepalive.py list                           # running procs (name, pid)
  lid_keepalive.py enable  --name <proc.exe>      # set lid=do-nothing + idle
  lid_keepalive.py enable  --pid  <pid>           # same, by pid
  lid_keepalive.py disable                        # restore previous lid action
  lid_keepalive.py status                         # show lid action + target

Requirements: running in an elevated (admin) shell for the powercfg
changes; process priority/affinity changes need PROCESS_*_INFORMATION
rights on the target (works for your own processes; system processes may
deny). If powercfg fails, the script still applies process tuning and
reports the permission issue.

Exit codes: 0 = ok, 1 = failure, 2 = bad usage.
"""

import ctypes
import ctypes.wintypes as wt
import json
import os
import subprocess
import sys
import time

# Runtime state lives OUTSIDE the skill folder so scripts/ stays pure code
# (skillhub rejects non-source files such as audit.log / *.json state dumps).
DATA_DIR = os.path.join(os.path.expanduser('~'), '.pcbutler')


def audit_append(action, detail, result):
    try:
        f = os.path.join(DATA_DIR, 'audit.log')
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(f, 'a', encoding='utf-8') as fh:
            fh.write(json.dumps({'ts': time.strftime('%Y-%m-%dT%H:%M:%S'),
                                 'action': action, 'detail': detail,
                                 'result': result}, ensure_ascii=False) + '\n')
    except Exception:
        pass

try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

STATE_FILE = os.path.join(DATA_DIR, 'lid_state.json')

# powercfg GUIDs
SCHEME_CURRENT = 'SCHEME_CURRENT'
SUB_BUTTONS = '4f971e89-eebd-4455-a8de-9e597175b567'   # Power buttons
LIDACTION = '5ca83367-6e45-459f-a27b-476b1d01c936'     # Lid switch action
# LIDACTION values: 0 = Do nothing, 1 = Sleep, 2 = Hibernate, 3 = Shut down

IDLE_PRIORITY_CLASS = 0x40
PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_SET_INFORMATION = 0x0200

kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)


# ---------------------------------------------------------------- helpers
def is_windows():
    return sys.platform.startswith('win')


def run(cmd):
    """Run a command, return (returncode, stdout_text)."""
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True,
                           text=True, encoding='utf-8', errors='replace')
        return p.returncode, (p.stdout or '') + (p.stderr or '')
    except Exception as exc:
        return -1, str(exc)


def get_lid_value(dc_or_ac):
    flag = 'getdcvalueindex' if dc_or_ac == 'dc' else 'getacvalueindex'
    rc, out = run('powercfg /%s %s %s %s' % (flag, SCHEME_CURRENT,
                                             SUB_BUTTONS, LIDACTION))
    if rc != 0:
        return None, out.strip()
    # output looks like: "Value: 0x1" or "0x0"
    for token in out.replace('\r', ' ').replace('\n', ' ').split():
        if token.lower().startswith('0x'):
            try:
                return int(token, 16), out.strip()
            except ValueError:
                pass
    return None, out.strip()


def set_lid_value(dc_or_ac, value):
    flag = 'setdcvalueindex' if dc_or_ac == 'dc' else 'setacvalueindex'
    rc, out = run('powercfg /%s %s %s %s %d'
                  % (flag, SCHEME_CURRENT, SUB_BUTTONS, LIDACTION, value))
    return rc == 0, out.strip()


def apply_scheme():
    rc, out = run('powercfg /setactive %s' % SCHEME_CURRENT)
    return rc == 0, out.strip()


def find_pid_by_name(name):
    name = name.lower()
    if not name.endswith('.exe'):
        name = name + '.exe'
    rc, out = run('tasklist /fo csv /nh')
    if rc != 0:
        return []
    pids = []
    for line in out.splitlines():
        line = line.strip()
        if not line:
            continue
        # "name","pid","..."  -> parse first two quoted fields
        parts = [p.strip().strip('"') for p in line.split('","')]
        if len(parts) >= 2 and parts[0].lower() == name:
            try:
                pids.append(int(parts[1]))
            except ValueError:
                pass
    return pids


def set_process_low_power(pid):
    """Set IDLE priority + single-core affinity. Returns (ok, detail)."""
    kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    kernel32.OpenProcess.restype = wt.HANDLE
    h = kernel32.OpenProcess(
        PROCESS_QUERY_INFORMATION | PROCESS_SET_INFORMATION, False, pid)
    if not h:
        return False, 'OpenProcess failed (pid=%d): %s' % (
            pid, ctypes.get_last_error())
    try:
        ok1 = kernel32.SetPriorityClass(h, IDLE_PRIORITY_CLASS)
        ok2 = kernel32.SetProcessAffinityMask(h, 1)
        if not ok1:
            return False, 'SetPriorityClass failed: %s' % ctypes.get_last_error()
        if not ok2:
            return False, 'SetProcessAffinityMask failed: %s' % ctypes.get_last_error()
        return True, 'priority=IDLE, affinity=core0'
    finally:
        kernel32.CloseHandle(h)


# ---------------------------------------------------------------- commands
def do_detect():
    print('--- pc-butler device detect ---')
    print('os               : %s (%s)' % (sys.platform, sys.version.split()[0]))
    if not is_windows():
        print('note             : non-Windows host; lid keepalive is Windows-only.')
        print('                   macOS: use `caffeinate -s -w <pid>` + `renice 20 -p <pid>`.')
        print('                   iPad : not applicable (no OS-level keepalive).')
        print('--- detect done ---')
        return 0
    # PCSystemType: 1=Desktop, 2=Mobile/Laptop, 3=Workstation, 4=EnterpriseServer...
    rc, out = run('wmic path Win32_ComputerSystem get PCSystemType /value')
    pcsys = None
    for line in out.splitlines():
        line = line.strip()
        if line.lower().startswith('pcsystemtype='):
            try:
                pcsys = int(line.split('=', 1)[1])
            except ValueError:
                pass
    is_laptop = (pcsys == 2)
    # Battery presence
    rc, bout = run('wmic path Win32_Battery get BatteryStatus /value')
    has_battery = any('batterystatus=' in l.lower() and
                      l.strip().lower() != 'batterystatus=' for l in bout.splitlines())
    print('pcsystemtype     : %s (%s)' % (pcsys, 'laptop' if is_laptop else 'desktop/server'))
    print('has_battery      : %s' % has_battery)
    print('has_lid          : %s' % (is_laptop and has_battery))
    ac, _ = get_lid_value('ac')
    dc, _ = get_lid_value('dc')
    print('lid_action AC    : %s (0=do-nothing 1=sleep 2=hibernate 3=shutdown)'
          % ac)
    print('lid_action DC    : %s' % dc)
    print('--- detect done ---')
    return 0


def do_list():
    print('--- running processes (name, pid) ---')
    rc, out = run('tasklist /fo csv /nh')
    if rc != 0:
        print('FAIL: tasklist failed: ' + out.strip())
        return 1
    seen = set()
    for line in out.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = [p.strip().strip('"') for p in line.split('","')]
        if len(parts) >= 2 and parts[0] not in seen:
            seen.add(parts[0])
            print('  %-30s %s' % (parts[0], parts[1]))
    print('--- list done ---')
    return 0


def do_enable(name, pid):
    if not is_windows():
        print('FAIL: lid keepalive is Windows-only. On macOS use '
              '`caffeinate -s -w <pid>` + `renice 20 -p <pid>`.')
        return 1
    # resolve process
    target_pid = None
    if pid:
        target_pid = pid
    elif name:
        pids = find_pid_by_name(name)
        if not pids:
            print('FAIL: no running process named %s' % name)
            return 1
        target_pid = pids[0]
        if len(pids) > 1:
            print('note: %d matches for %s, using pid=%d (use --pid to pick)'
                  % (len(pids), name, target_pid))
    else:
        print('FAIL: provide --name <proc.exe> or --pid <pid>')
        return 2

    # backup + set lid action
    ac_prev, _ = get_lid_value('ac')
    dc_prev, _ = get_lid_value('dc')
    saved = {'ac': ac_prev, 'dc': dc_prev}
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(STATE_FILE, 'w', encoding='utf-8') as f:
        json.dump(saved, f)

    lid_ok = True
    detail = ''
    if ac_prev is None or dc_prev is None:
        lid_ok = False
        detail = ' (could not read current lid value; need admin?)'
    else:
        ok1, o1 = set_lid_value('ac', 0)
        ok2, o2 = set_lid_value('dc', 0)
        ok3, o3 = apply_scheme()
        lid_ok = ok1 and ok2 and ok3
        if not lid_ok:
            detail = ' (powercfg failed: %s | %s | %s)' % (o1, o2, o3)

    proc_ok, proc_detail = set_process_low_power(target_pid)

    print('--- lid keepalive enabled ---')
    print('target_process   : pid=%d' % target_pid)
    print('process_tuning   : %s%s' % ('OK' if proc_ok else 'FAIL',
                                       '' if proc_ok else ' - ' + proc_detail))
    print('lid_action       : %s%s' % ('set to Do-nothing (0)'
                                       if lid_ok else 'NOT changed' + detail,
                                       ''))
    if lid_ok:
        print('previous_lid     : AC=%s DC=%s (restored by `disable`)'
              % (ac_prev, dc_prev))
    print('tradeoff         : machine stays ON with lid closed and may run '
          'warm/drain battery; target kept at minimum CPU.')
    print('--- run `lid_keepalive.py disable` to restore lid behavior ---')
    audit_append('lid.enable', 'pid=%d lid=%s proc=%s' % (
        target_pid, 'set' if lid_ok else 'fail', 'ok' if proc_ok else 'fail'),
        'ok' if (lid_ok or proc_ok) else 'fail')
    return 0 if (lid_ok or proc_ok) else 1


def do_disable():
    if not os.path.exists(STATE_FILE):
        print('note: no saved lid state; nothing to restore.')
        return 0
    with open(STATE_FILE, 'r', encoding='utf-8') as f:
        saved = json.load(f)
    ac_prev = saved.get('ac', 1)
    dc_prev = saved.get('dc', 1)
    ok1, o1 = set_lid_value('ac', ac_prev)
    ok2, o2 = set_lid_value('dc', dc_prev)
    ok3, o3 = apply_scheme()
    ok = ok1 and ok2 and ok3
    try:
        os.remove(STATE_FILE)
    except OSError:
        pass
    print('--- lid keepalive disabled ---')
    print('lid_action       : %s (restored AC=%s DC=%s)' % (
        'restored' if ok else 'FAILED - ' + ' | '.join([o1, o2, o3]),
        ac_prev, dc_prev))
    audit_append('lid.disable', 'ac=%s dc=%s' % (ac_prev, dc_prev),
                 'ok' if ok else 'fail')
    return 0 if ok else 1


def do_status():
    print('--- lid keepalive status ---')
    if not is_windows():
        print('os               : non-Windows (Windows-only feature)')
        print('--- status done ---')
        return 0
    ac, _ = get_lid_value('ac')
    dc, _ = get_lid_value('dc')
    print('lid_action AC    : %s (0=do-nothing 1=sleep 2=hibernate 3=shutdown)'
          % ac)
    print('lid_action DC    : %s' % dc)
    print('keepalive_active : %s' % os.path.exists(STATE_FILE))
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, 'r', encoding='utf-8') as f:
            saved = json.load(f)
        print('saved_previous   : AC=%s DC=%s' % (saved.get('ac'),
                                                  saved.get('dc')))
    print('--- status done ---')
    return 0


# ---------------------------------------------------------------- cli
def main():
    argv = sys.argv[1:]
    if not argv:
        print(__doc__.strip().split('Usage')[-1].strip())
        return 2
    cmd = argv[0].lower()
    name = None
    pid = None
    i = 1
    while i < len(argv):
        a = argv[i]
        if a == '--name' and i + 1 < len(argv):
            name = argv[i + 1]; i += 2
        elif a == '--pid' and i + 1 < len(argv):
            try:
                pid = int(argv[i + 1])
            except ValueError:
                print('FAIL: --pid must be an integer')
                return 2
            i += 2
        else:
            print('unknown option: %s' % a)
            return 2

    if cmd == 'detect':
        return do_detect()
    if cmd == 'list':
        return do_list()
    if cmd == 'enable':
        return do_enable(name, pid)
    if cmd == 'disable':
        return do_disable()
    if cmd == 'status':
        return do_status()
    print('unknown command: %s' % cmd)
    return 2


if __name__ == '__main__':
    sys.exit(main())
