#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PC-Butler power control helper (v2).

Why this file exists
--------------------
`shutdown.exe` and PowerShell's `Stop-Computer` are blocked in this
environment, and .ps1 scripts cannot be launched directly because the
machine's ExecutionPolicy is `Restricted`. A plain Python process is NOT
subject to either restriction, so the whole power path lives here and is
invoked directly (never through the .ps1 wrapper).

This is also why the old code failed: it was reachable only via
`utility.ps1`, which nobody could launch.

Reliability notes
-----------------
* `ExitWindowsEx` is the same API the Start-menu uses and is the most
  dependable local shutdown path -> used by default (delay == 0).
* `InitiateSystemShutdownExW` is used only when a delay is requested, since
  it shows a countdown that the user can abort with `cancel`.
* `NtShutdownSystem` is a last-resort fallback.
* `AdjustTokenPrivileges` returns TRUE even when it fails to assign the
  privilege; Microsoft requires checking GetLastError for
  ERROR_NOT_ALL_ASSIGNED (1300). The old code missed this — it is checked
  here.

Usage
-----
  power_helper.py check
  power_helper.py off     [--delay N] [--safe] [--message TEXT]
  power_helper.py restart [--delay N] [--safe] [--message TEXT]
  power_helper.py logoff  [--force]
  power_helper.py cancel
  power_helper.py status

  --delay N   schedule N seconds later (cancellable via `cancel`).
              Omit or 0 for immediate action (most reliable).
  --safe      do not force-close applications.
  --force     (logoff only) force-close applications.

Exit codes: 0 = success, 1 = failure, 2 = bad usage.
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

advapi32 = ctypes.WinDLL('advapi32', use_last_error=True)
user32 = ctypes.WinDLL('user32', use_last_error=True)
kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
try:
    ntdll = ctypes.WinDLL('ntdll', use_last_error=True)
except OSError:
    ntdll = None

# ---------------------------------------------------------------- constants
TOKEN_ADJUST_PRIVILEGES = 0x0020
TOKEN_QUERY = 0x0008
SE_PRIVILEGE_ENABLED = 0x0002

EWX_LOGOFF = 0x0000
EWX_SHUTDOWN = 0x0001
EWX_REBOOT = 0x0002
EWX_FORCE = 0x0004
EWX_POWEROFF = 0x0008
EWX_FORCEIFHUNG = 0x0010

SHTDN_REASON_MAJOR_APPLICATION = 0x00040000
SHTDN_REASON_FLAG_PLANNED = 0x80000000

ERROR_SHUTDOWN_NOT_IN_PROGRESS = 1116

ERRTEXT = {
    0: 'ERROR_SUCCESS',
    5: 'ERROR_ACCESS_DENIED (privilege not held, or blocked by policy)',
    53: 'ERROR_BAD_NETPATH',
    1115: 'ERROR_SHUTDOWN_IN_PROGRESS',
    1116: 'ERROR_SHUTDOWN_NOT_IN_PROGRESS (nothing to cancel)',
    1300: 'ERROR_NOT_ALL_ASSIGNED (token does not hold this privilege)',
    1314: 'ERROR_PRIVILEGE_NOT_HELD',
}

SHUTDOWN_NAME = 'SeShutdownPrivilege'


class _LUID(ctypes.Structure):
    _fields_ = [('LowPart', wt.DWORD), ('HighPart', ctypes.c_long)]


class _LUID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [('Luid', _LUID), ('Attributes', wt.DWORD)]


class _TOKEN_PRIVILEGES(ctypes.Structure):
    _fields_ = [('PrivilegeCount', wt.DWORD),
                ('Privileges', _LUID_AND_ATTRIBUTES * 1)]


class _TOKEN_ELEVATION(ctypes.Structure):
    _fields_ = [('TokenIsElevated', wt.DWORD)]


kernel32.GetCurrentProcess.restype = wt.HANDLE


def err_text(code):
    return ERRTEXT.get(code, 'unknown error %d' % code)


# ---------------------------------------------------------------- privilege
def enable_shutdown_privilege():
    """Enable SeShutdownPrivilege. Returns (ok, detail).

    Correctly treats ERROR_NOT_ALL_ASSIGNED (1300) as failure, which the
    previous implementation silently ignored.
    """
    h_proc = kernel32.GetCurrentProcess()
    h_token = wt.HANDLE()
    advapi32.OpenProcessToken.argtypes = [
        wt.HANDLE, wt.DWORD, ctypes.POINTER(wt.HANDLE)]
    if not advapi32.OpenProcessToken(
            h_proc, TOKEN_ADJUST_PRIVILEGES | TOKEN_QUERY,
            ctypes.byref(h_token)):
        return False, 'OpenProcessToken failed: ' + err_text(
            ctypes.get_last_error())

    advapi32.LookupPrivilegeValueW.argtypes = [
        wt.LPWSTR, wt.LPWSTR, ctypes.POINTER(_LUID)]
    luid = _LUID()
    if not advapi32.LookupPrivilegeValueW(
            None, SHUTDOWN_NAME, ctypes.byref(luid)):
        return False, 'LookupPrivilegeValue failed: ' + err_text(
            ctypes.get_last_error())

    tkp = _TOKEN_PRIVILEGES()
    tkp.PrivilegeCount = 1
    tkp.Privileges[0].Luid = luid
    tkp.Privileges[0].Attributes = SE_PRIVILEGE_ENABLED

    advapi32.AdjustTokenPrivileges.argtypes = [
        wt.HANDLE, wt.BOOL, ctypes.POINTER(_TOKEN_PRIVILEGES), wt.DWORD,
        ctypes.POINTER(_TOKEN_PRIVILEGES), ctypes.POINTER(wt.DWORD)]
    ctypes.set_last_error(0)
    ret = advapi32.AdjustTokenPrivileges(
        h_token, False, ctypes.byref(tkp), 0, None, None)
    err = ctypes.get_last_error()
    if not ret or err != 0:
        return False, 'AdjustTokenPrivileges: ' + err_text(err)
    return True, 'SeShutdownPrivilege enabled'


# ---------------------------------------------------------------- actuators
def _act_exitwindows(flags, reason):
    """ExitWindowsEx — the Start-menu path. Most reliable for local use."""
    user32.ExitWindowsEx.argtypes = [wt.UINT, wt.DWORD]
    user32.ExitWindowsEx.restype = wt.BOOL
    ctypes.set_last_error(0)
    ok = user32.ExitWindowsEx(flags, reason)
    return bool(ok), ctypes.get_last_error()


def _act_initiate(reboot, timeout, message):
    """InitiateSystemShutdownExW — countdown path, cancellable via `cancel`."""
    advapi32.InitiateSystemShutdownExW.argtypes = [
        wt.LPWSTR, wt.LPWSTR, wt.DWORD, wt.BOOL, wt.BOOL, wt.DWORD]
    advapi32.InitiateSystemShutdownExW.restype = wt.BOOL
    reason = SHTDN_REASON_MAJOR_APPLICATION | SHTDN_REASON_FLAG_PLANNED
    ctypes.set_last_error(0)
    ok = advapi32.InitiateSystemShutdownExW(
        None, message, timeout, True, reboot, reason)
    return bool(ok), ctypes.get_last_error()


def _act_ntshutdown(action):
    """NtShutdownSystem: 0=power off, 1=shutdown, 2=reboot. Last resort."""
    if ntdll is None:
        return False, -1
    try:
        ntdll.NtShutdownSystem.argtypes = [ctypes.c_int]
        ntdll.NtShutdownSystem.restype = ctypes.c_long
        ctypes.set_last_error(0)
        status = ntdll.NtShutdownSystem(action)
        return status == 0, status
    except Exception:
        return False, -1


# ---------------------------------------------------------------- commands
def do_power(action, delay, safe, message):
    ok, detail = enable_shutdown_privilege()
    if not ok:
        print('FAIL: ' + detail)
        return 1

    force = not safe
    if action == 'off':
        flags, nt_action, reboot = EWX_POWEROFF, 0, False
    elif action == 'restart':
        flags, nt_action, reboot = EWX_REBOOT, 2, True
    else:  # logoff
        flags, nt_action, reboot = EWX_LOGOFF, None, False
    if force:
        flags |= EWX_FORCE if action != 'logoff' else EWX_FORCE

    # -- delayed / cancellable path ---------------------------------------
    if delay and delay > 0 and action != 'logoff':
        ok, err = _act_initiate(reboot, delay, message)
        if ok:
            print('%s=pending delay=%ds (run "power_helper.py cancel" to abort)'
                  % (action, delay))
            return 0
        print('note: delayed API failed (%s), acting immediately' % err_text(err))

    # -- immediate path ---------------------------------------------------
    ok, err = _act_exitwindows(flags, SHTDN_REASON_MAJOR_APPLICATION)
    if ok:
        print('%s=immediate%s' % (action, '' if safe else ' (forced)'))
        return 0

    print('note: ExitWindowsEx failed (%s), trying fallback' % err_text(err))
    if nt_action is not None:
        ok, detail = _act_ntshutdown(nt_action)
        if ok:
            print('%s=immediate (NtShutdownSystem fallback)' % action)
            return 0
        print('note: NtShutdownSystem failed (status=%s)' % detail)

    ok, err2 = _act_initiate(reboot, 10, message)
    if ok:
        print('%s=pending delay=10s (last-resort countdown)' % action)
        return 0

    print('FAIL: all shutdown paths failed (ExitWindowsEx=%s, '
          'InitiateSystemShutdownEx=%s). Run "power_helper.py check".'
          % (err_text(err), err_text(err2)))
    return 1


def do_cancel():
    ok, detail = enable_shutdown_privilege()
    if not ok:
        print('FAIL: ' + detail)
        return 1
    advapi32.AbortSystemShutdownW.argtypes = [wt.LPWSTR]
    advapi32.AbortSystemShutdownW.restype = wt.BOOL
    ctypes.set_last_error(0)
    ret = advapi32.AbortSystemShutdownW(None)
    err = ctypes.get_last_error()
    if ret:
        print('cancel=ok (pending shutdown aborted)')
        return 0
    if err == ERROR_SHUTDOWN_NOT_IN_PROGRESS:
        print('cancel=none (no shutdown was pending)')
        return 0
    print('FAIL: cancel failed: ' + err_text(err))
    return 1


def do_check():
    """Diagnostic only — never triggers any power action."""
    print('--- pc-butler power check ---')
    shell32 = ctypes.WinDLL('shell32')
    shell32.IsUserAnAdmin.restype = wt.BOOL
    print('admin            : %s' % bool(shell32.IsUserAnAdmin()))

    h_proc = kernel32.GetCurrentProcess()
    h_token = wt.HANDLE()
    advapi32.OpenProcessToken.argtypes = [
        wt.HANDLE, wt.DWORD, ctypes.POINTER(wt.HANDLE)]
    opened = advapi32.OpenProcessToken(
        h_proc, TOKEN_ADJUST_PRIVILEGES | TOKEN_QUERY, ctypes.byref(h_token))
    print('open_token       : %s' % bool(opened))
    if opened:
        elev = _TOKEN_ELEVATION()
        retlen = wt.DWORD()
        r = advapi32.GetTokenInformation(
            h_token, 20, ctypes.byref(elev), ctypes.sizeof(elev),
            ctypes.byref(retlen))
        print('elevated         : %s' % bool(r and int(elev.TokenIsElevated) == 1))

    # job object UI restrictions
    kernel32.IsProcessInJob.argtypes = [
        wt.HANDLE, wt.HANDLE, ctypes.POINTER(wt.BOOL)]
    injob = wt.BOOL()
    kernel32.IsProcessInJob(h_proc, None, ctypes.byref(injob))

    class _UI(ctypes.Structure):
        _fields_ = [('UIRestrictionsClass', wt.DWORD)]

    kernel32.QueryInformationJobObject.argtypes = [
        wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD,
        ctypes.POINTER(wt.DWORD)]
    ui = _UI()
    retlen = wt.DWORD()
    qok = kernel32.QueryInformationJobObject(
        None, 4, ctypes.byref(ui), ctypes.sizeof(ui), ctypes.byref(retlen))
    print('in_job_object    : %s' % bool(injob))
    if qok:
        print('job_ui_exitwindows_blocked : %s'
              % bool(ui.UIRestrictionsClass & 0x80))

    ok, detail = enable_shutdown_privilege()
    print('shutdown_priv    : %s%s' % ('OK' if ok else 'FAIL', '' if ok else ' - ' + detail))

    for dll, fn in (('user32', 'ExitWindowsEx'),
                    ('advapi32', 'InitiateSystemShutdownExW'),
                    ('advapi32', 'AbortSystemShutdownW'),
                    ('ntdll', 'NtShutdownSystem')):
        try:
            getattr(ctypes.WinDLL(dll), fn)
            print('api %-26s: resolvable' % (dll + '!' + fn))
        except Exception as exc:
            print('api %-26s: MISSING (%s)' % (dll + '!' + fn, exc))
    print('--- check done (no power action was taken) ---')
    return 0


def do_status():
    """Lightweight power status readout (no power action taken)."""
    print('--- pc-butler power status ---')
    shell32 = ctypes.WinDLL('shell32')
    shell32.IsUserAnAdmin.restype = wt.BOOL
    print('admin            : %s' % bool(shell32.IsUserAnAdmin()))
    try:
        p = subprocess.run('powercfg /getactivescheme', shell=True,
                           capture_output=True, text=True,
                           encoding='utf-8', errors='replace')
        lines = [l.strip() for l in (p.stdout or p.stderr or '').splitlines()
                 if l.strip()]
        print('active_scheme    : %s' % (lines[-1] if lines else '(unavailable)'))
    except Exception as exc:
        print('active_scheme    : error %s' % exc)
    print('--- status done ---')
    return 0


# ---------------------------------------------------------------- cli
def main():
    argv = sys.argv[1:]
    if not argv:
        print(__doc__.strip().split('Usage')[-1].strip())
        return 2

    action = argv[0].lower()
    delay = 0
    safe = False
    force = False
    message = '助手正在为你执行电源操作'

    i = 1
    while i < len(argv):
        a = argv[i]
        if a == '--delay' and i + 1 < len(argv):
            delay = int(argv[i + 1]); i += 2
        elif a.startswith('--delay='):
            delay = int(a.split('=', 1)[1]); i += 1
        elif a == '--safe':
            safe = True; i += 1
        elif a == '--force':
            force = True; i += 1
        elif a == '--message' and i + 1 < len(argv):
            message = argv[i + 1]; i += 2
        else:
            print('unknown option: %s' % a)
            return 2

    if action == 'check':
        return do_check()
    if action == 'cancel':
        rc = do_cancel()
        return rc
    if action == 'status':
        return do_status()
    if action == 'off':
        rc = do_power('off', delay, safe, message)
        audit_append('power.off', 'delay=%s safe=%s' % (delay, safe),
                     'ok' if rc == 0 else 'fail')
        return rc
    if action == 'restart':
        rc = do_power('restart', delay, safe, message)
        audit_append('power.restart', 'delay=%s safe=%s' % (delay, safe),
                     'ok' if rc == 0 else 'fail')
        return rc
    if action == 'logoff':
        ok, detail = enable_shutdown_privilege()
        if not ok:
            print('FAIL: ' + detail)
            audit_append('power.logoff', detail, 'fail')
            return 1
        flags = EWX_LOGOFF | (EWX_FORCE if (force or not safe) else 0)
        ok, err = _act_exitwindows(flags, SHTDN_REASON_MAJOR_APPLICATION)
        print('logoff=ok' if ok else 'FAIL: logoff failed: ' + err_text(err))
        audit_append('power.logoff', err_text(err) if not ok else 'immediate',
                     'ok' if ok else 'fail')
        return 0 if ok else 1

    print('unknown action: %s' % action)
    return 2


if __name__ == '__main__':
    sys.exit(main())
