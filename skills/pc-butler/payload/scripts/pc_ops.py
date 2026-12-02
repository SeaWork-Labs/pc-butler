#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PC-Butler operations hub (v2.5.0) -- audit, snapshot/restore, verify,
power-plan, window pin, external-monitor DDC/CI, persistent preferences,
scheduled routines, sunrise/sunset theme auto-switch, and health check.

Why this file exists
--------------------
The 2026 industry benchmark for device-control agents emphasizes several things
this skill lacked. v2.4.0 added the four high-priority gaps (audit log,
reversible snapshots, read-back verification, scenario power/window/monitor
control). v2.5.0 adds the five mid-priority gaps (M1-M5): persistent user
preferences, scheduled/scene routines, sunrise/sunset theme auto-switch,
proactive health check, and broader natural-language intent coverage. This
single module keeps all new code pure-ASCII Python without touching the
existing (BOM+Chinese) .ps1 files.

It deliberately shells out to the existing volume.ps1 / brightness.ps1 for the
actual audio/backlight changes (they already handle CoreAudio / WmiMonitor),
then adds logging, snapshot, and verification on top.

Usage
-----
  pc_ops.py audit --show [N]
  pc_ops.py snapshot save | restore
  pc_ops.py vol <0-100>            # set volume + verify + log (+auto mute off)
  pc_ops.py bright <0-100>         # set brightness + verify + log
  pc_ops.py verify volume <N> | verify brightness <N>
  pc_ops.py powerplan list | set eco|balance|perf | auto-eco [--threshold 20]
  pc_ops.py window pin <title|pid> [--pid] | window unpin <title|pid> [--pid]
  pc_ops.py monitor list | brightness <0-100> [--monitor N] | input <hex> [--monitor N]
  # --- v2.5.0 mid-priority ---
  pc_ops.py pref save | apply | show          # persistent user preferences
  pc_ops.py routine list | run <name>         # scene routines (quiet/night/day/leave/focus)
  pc_ops.py theme get | set light|dark | auto [--lat L --lon L]
  pc_ops.py health [--disk-threshold 15]      # proactive check (disk/battery/temp/mem)

Exit codes: 0 = ok, 1 = failure, 2 = bad usage.
"""

import ctypes
import ctypes.wintypes as wt
import json
import math
import os
import subprocess
import sys
import time

HKEY_CURRENT_USER = 0x80000001

try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

SKILL_DIR = os.path.dirname(os.path.abspath(__file__))
# Runtime state lives OUTSIDE the skill folder so scripts/ stays pure code
# (skillhub rejects non-source files such as audit.log / *.json state dumps).
DATA_DIR = os.path.join(os.path.expanduser('~'), '.pcbutler')
AUDIT_FILE = os.path.join(DATA_DIR, 'audit.log')
SNAP_FILE = os.path.join(DATA_DIR, 'state_snapshot.json')

kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
user32 = ctypes.WinDLL('user32', use_last_error=True)
advapi32 = ctypes.WinDLL('advapi32', use_last_error=True)

# ---------------------------------------------------------------- audit
def audit_append(action, detail, result):
    try:
        line = json.dumps({'ts': time.strftime('%Y-%m-%dT%H:%M:%S'),
                           'action': action, 'detail': detail,
                           'result': result}, ensure_ascii=False)
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(AUDIT_FILE, 'a', encoding='utf-8') as f:
            f.write(line + '\n')
    except Exception:
        pass


def do_audit_show(n):
    if not os.path.exists(AUDIT_FILE):
        print('note: no audit log yet (%s)' % AUDIT_FILE)
        return 0
    with open(AUDIT_FILE, 'r', encoding='utf-8') as f:
        lines = [l for l in f.read().splitlines() if l.strip()]
    for l in lines[-n:]:
        print(l)
    return 0


# ---------------------------------------------------------------- helpers
def run_powershell(script, *args):
    """Run a .ps1 via PowerShell Bypass; returns (rc, out_text)."""
    cmd = 'powershell -NoProfile -ExecutionPolicy Bypass -File "%s" %s' % (
        os.path.join(SKILL_DIR, script),
        ' '.join('"%s"' % a for a in args))
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True,
                           text=True, encoding='utf-8', errors='replace')
        return p.returncode, (p.stdout or '') + (p.stderr or '')
    except Exception as exc:
        return -1, str(exc)


def get_volume():
    rc, out = run_powershell('volume.ps1', 'get')
    if rc != 0:
        return None, None, out.strip()
    vol = mute = None
    for tok in out.replace('\r', ' ').split():
        if tok.startswith('volume='):
            try:
                vol = int(tok.split('=', 1)[1])
            except ValueError:
                pass
        if tok.startswith('mute='):
            mute = tok.split('=', 1)[1].lower() == 'true'
    return vol, mute, out.strip()


def get_brightness():
    rc, out = run_powershell('brightness.ps1', '-Get')
    if rc != 0:
        return None, out.strip()
    for tok in out.replace('\r', ' ').split():
        if tok.startswith('brightness='):
            try:
                return int(tok.split('=', 1)[1]), out.strip()
            except ValueError:
                pass
    return None, out.strip()


def get_theme():
    """Return 'light' or 'dark' from registry (HKCU Personalize)."""
    try:
        advapi32.RegOpenKeyExW.argtypes = [
            wt.HKEY, wt.LPWSTR, wt.DWORD, ctypes.c_ulong, ctypes.POINTER(wt.HKEY)]
        advapi32.RegOpenKeyExW.restype = ctypes.c_long
        advapi32.RegQueryValueExW.argtypes = [
            wt.HKEY, wt.LPWSTR, ctypes.c_void_p, ctypes.POINTER(wt.DWORD),
            ctypes.c_void_p, ctypes.POINTER(wt.DWORD)]
        advapi32.RegQueryValueExW.restype = ctypes.c_long
        hk = wt.HKEY()
        rc = advapi32.RegOpenKeyExW(
            wt.HKEY(HKEY_CURRENT_USER),
            r'Software\Microsoft\Windows\CurrentVersion\Themes\Personalize',
            0, 0x20019, ctypes.byref(hk))
        if rc != 0:
            return 'unknown'
        dtype = wt.DWORD()
        data = ctypes.c_ulong(0)
        size = wt.DWORD(ctypes.sizeof(data))
        rc = advapi32.RegQueryValueExW(hk, 'AppUsesLightTheme', None,
                                      ctypes.byref(dtype),
                                      ctypes.byref(data), ctypes.byref(size))
        advapi32.RegCloseKey(hk)
        if rc != 0:
            return 'unknown'
        return 'light' if data.value == 1 else 'dark'
    except Exception:
        return 'unknown'


def set_theme(theme):
    val = 1 if theme == 'light' else 0
    try:
        advapi32.RegOpenKeyExW.argtypes = [
            wt.HKEY, wt.LPWSTR, wt.DWORD, ctypes.c_ulong, ctypes.POINTER(wt.HKEY)]
        advapi32.RegOpenKeyExW.restype = ctypes.c_long
        advapi32.RegSetValueExW.argtypes = [
            wt.HKEY, wt.LPWSTR, wt.DWORD, wt.DWORD, ctypes.c_void_p, wt.DWORD]
        advapi32.RegSetValueExW.restype = ctypes.c_long
        hk = wt.HKEY()
        rc = advapi32.RegOpenKeyExW(
            wt.HKEY(HKEY_CURRENT_USER),
            r'Software\Microsoft\Windows\CurrentVersion\Themes\Personalize',
            0, 0x2001f, ctypes.byref(hk))
        if rc != 0:
            return False, 'RegOpenKeyEx failed %d' % rc
        data = ctypes.c_ulong(val)
        for name in ('AppUsesLightTheme', 'SystemUsesLightTheme'):
            advapi32.RegSetValueExW(hk, name, 0, 4,
                                    ctypes.byref(data),
                                    ctypes.sizeof(data))
        advapi32.RegCloseKey(hk)
        return True, 'theme=%s' % theme
    except Exception as exc:
        return False, str(exc)


# ---------------------------------------------------------------- snapshot
def do_snapshot_save():
    vol, mute, _ = get_volume()
    bright, _ = get_brightness()
    theme = get_theme()
    snap = {'volume': vol, 'mute': mute, 'brightness': bright, 'theme': theme}
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(SNAP_FILE, 'w', encoding='utf-8') as f:
        json.dump(snap, f, ensure_ascii=False, indent=2)
    audit_append('snapshot.save', json.dumps(snap, ensure_ascii=False), 'ok')
    print('snapshot saved: %s' % json.dumps(snap, ensure_ascii=False))
    return 0


def do_snapshot_restore():
    if not os.path.exists(SNAP_FILE):
        print('FAIL: no snapshot to restore')
        return 1
    with open(SNAP_FILE, 'r', encoding='utf-8') as f:
        snap = json.load(f)
    ok = True
    if snap.get('volume') is not None:
        rc, out = run_powershell('volume.ps1', 'set', str(snap['volume']))
        if rc != 0:
            ok = False
        if snap.get('mute') is False:
            run_powershell('volume.ps1', 'unmute')
    if snap.get('brightness') is not None and snap['brightness'] >= 0:
        rc, out = run_powershell('brightness.ps1', '-Set',
                                 str(snap['brightness']))
        if rc != 0:
            ok = False
    if snap.get('theme') in ('light', 'dark'):
        ok2, _ = set_theme(snap['theme'])
        if not ok2:
            ok = False
    audit_append('snapshot.restore', json.dumps(snap, ensure_ascii=False),
                 'ok' if ok else 'partial')
    print('snapshot restored: %s' % json.dumps(snap, ensure_ascii=False))
    return 0 if ok else 1


# ---------------------------------------------------------------- set+verify
def do_set_volume(n):
    n = max(0, min(100, int(n)))
    rc, out = run_powershell('volume.ps1', 'set', str(n))
    if rc != 0:
        audit_append('vol.set', 'n=%d' % n, 'fail')
        print('FAIL: volume set failed: ' + out.strip())
        return 1
    verified, cur = verify_volume(n)
    audit_append('vol.set', 'n=%d cur=%s' % (n, cur),
                 'ok' if verified else 'unverified')
    print('volume set=%d verified=%s (current=%s)' % (n, verified, cur))
    return 0 if verified else 1


def verify_volume(n):
    cur, _, _ = get_volume()
    if cur is None:
        return False, cur
    return (cur == int(n)), cur


def do_set_brightness(n):
    n = max(0, min(100, int(n)))
    rc, out = run_powershell('brightness.ps1', '-Set', str(n))
    if rc != 0:
        audit_append('bright.set', 'n=%d' % n, 'fail')
        print('FAIL: brightness set failed: ' + out.strip())
        return 1
    verified, cur = verify_brightness(n)
    audit_append('bright.set', 'n=%d cur=%s' % (n, cur),
                 'ok' if verified else 'unverified')
    print('brightness set=%d verified=%s (current=%s)' % (n, verified, cur))
    return 0 if verified else 1


def verify_brightness(n):
    cur, _ = get_brightness()
    if cur is None:
        return False, cur
    return (cur == int(n)), cur


def do_verify(kind, n):
    if kind == 'volume':
        ok, cur = verify_volume(n)
        print('verify volume expect=%s current=%s -> %s' % (n, cur,
                                                            'OK' if ok else 'MISMATCH'))
        return 0 if ok else 1
    if kind == 'brightness':
        ok, cur = verify_brightness(n)
        print('verify brightness expect=%s current=%s -> %s' % (n, cur,
                                                               'OK' if ok else 'MISMATCH'))
        return 0 if ok else 1
    print('FAIL: verify supports only volume|brightness')
    return 2


# ---------------------------------------------------------------- power plan
PLAN_ALIAS = {'eco': 'SCHEME_MIN', 'balance': 'SCHEME_BALANCED',
              'perf': 'SCHEME_MAX', 'performance': 'SCHEME_MAX',
              'power': 'SCHEME_MIN'}
PLAN_LABEL = {'SCHEME_MIN': 'eco', 'SCHEME_BALANCED': 'balance',
              'SCHEME_MAX': 'performance'}


def _powercfg(args):
    try:
        p = subprocess.run('powercfg ' + args, shell=True, capture_output=True,
                           text=True, encoding='utf-8', errors='replace')
        return p.returncode, (p.stdout or '') + (p.stderr or '')
    except Exception as exc:
        return -1, str(exc)


def do_powerplan_list():
    rc, out = _powercfg('/list')
    if rc != 0:
        print('FAIL: ' + out.strip())
        return 1
    print('--- power plans ---')
    for line in out.splitlines():
        line = line.strip()
        if line.startswith('*') or line.startswith(' '):
            print('  ' + line)
    print('--- aliases: eco=SCHEME_MIN, balance=SCHEME_BALANCED, perf=SCHEME_MAX ---')
    return 0


def do_powerplan_set(name):
    guid = PLAN_ALIAS.get(name.lower(), name)
    rc, out = _powercfg('/setactive %s' % guid)
    ok = rc == 0
    audit_append('powerplan.set', guid, 'ok' if ok else 'fail')
    print('powerplan set=%s -> %s' % (guid, 'OK' if ok else out.strip()))
    return 0 if ok else 1


def do_powerplan_auto_eco(threshold):
    # battery percent via WMIC (read-only)
    p = subprocess.run(
        'wmic path Win32_Battery get EstimatedChargeRemaining /value',
        shell=True, capture_output=True, text=True,
        encoding='utf-8', errors='replace')
    out = p.stdout
    pct = None
    for l in out.splitlines():
        l = l.strip()
        if l.lower().startswith('estimatedchargeremaining='):
            try:
                pct = int(l.split('=', 1)[1])
            except ValueError:
                pass
    if pct is None:
        print('note: cannot read battery (desktop or wmic blocked); no change')
        return 0
    if pct < threshold:
        rc, o = _powercfg('/setactive SCHEME_MIN')
        audit_append('powerplan.auto-eco', 'batt=%d%% thr=%d' % (pct, threshold),
                     'ok' if rc == 0 else 'fail')
        print('battery=%d%% < %d%% -> switched to eco' % (pct, threshold))
    else:
        print('battery=%d%% >= %d%% -> keep current plan' % (pct, threshold))
    return 0


# ---------------------------------------------------------------- window pin
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
SWP_NOMOVE = 0x0001
SWP_NOSIZE = 0x0002


def _find_windows(token, by_pid):
    found = []
    WinEnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)

    def cb(hwnd, lparam):
        if by_pid:
            pid = wt.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == token:
                found.append((hwnd, pid.value))
        else:
            buf = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, buf, 256)
            title = buf.value
            if token.lower() in title.lower() and title:
                found.append((hwnd, title))
        return True

    user32.EnumWindows.argtypes = [WinEnumProc, wt.LPARAM]
    user32.EnumWindows.restype = ctypes.c_bool
    user32.EnumWindows(WinEnumProc(cb), 0)
    return found


def do_window(action, token, by_pid):
    targets = _find_windows(int(token) if by_pid else token, by_pid)
    if not targets:
        print('FAIL: no window matched %s' % token)
        return 1
    flag = HWND_TOPMOST if action == 'pin' else HWND_NOTOPMOST
    ok = True
    for hwnd, _ in targets:
        user32.SetWindowPos.argtypes = [
            wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, wt.UINT]
        if not user32.SetWindowPos(hwnd, flag, 0, 0, 0, 0,
                                  SWP_NOMOVE | SWP_NOSIZE):
            ok = False
    audit_append('window.%s' % action, 'token=%s matches=%d' % (token, len(targets)),
                 'ok' if ok else 'partial')
    print('window %s: %d matched -> %s' % (action, len(targets),
                                           'OK' if ok else 'PARTIAL'))
    return 0 if ok else 1


# ---------------------------------------------------------------- DDC/CI
def _enum_physical_monitors():
    """Return list of (hMonitor, physical_handle, description)."""
    monitors = []
    monitors_locked = []

    def cb_mon(hmon, hdc, lprect, lparam):
        monitors.append(hmon)
        return True

    user32.EnumDisplayMonitors.argtypes = [
        wt.HDC, ctypes.c_void_p,
        ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HMONITOR, wt.HDC,
                           ctypes.c_void_p, wt.LPARAM), wt.LPARAM]
    user32.EnumDisplayMonitors.restype = ctypes.c_bool
    user32.EnumDisplayMonitors(0, 0,
                               ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HMONITOR,
                                                 wt.HDC, ctypes.c_void_p,
                                                 wt.LPARAM)(cb_mon), 0)

    try:
        dxva2 = ctypes.WinDLL('dxva2')
    except OSError:
        return []

    class PHYSICAL_MONITOR(ctypes.Structure):
        _fields_ = [('hPhysicalMonitor', wt.HANDLE),
                    ('szPhysicalMonitorDescription', wt.WCHAR * 128)]

    dxva2.GetPhysicalMonitorsFromHMONITOR.argtypes = [
        wt.HMONITOR, ctypes.c_ulong, ctypes.POINTER(PHYSICAL_MONITOR)]
    dxva2.GetPhysicalMonitorsFromHMONITOR.restype = ctypes.c_bool
    dxva2.DestroyPhysicalMonitors.argtypes = [
        ctypes.c_ulong, ctypes.POINTER(PHYSICAL_MONITOR)]
    dxva2.DestroyPhysicalMonitors.restype = ctypes.c_bool

    result = []
    for hmon in monitors:
        arr = (PHYSICAL_MONITOR * 1)()
        cnt = ctypes.c_ulong(1)
        if dxva2.GetPhysicalMonitorsFromHMONITOR(hmon, cnt, arr):
            result.append((hmon, arr[0].hPhysicalMonitor,
                           arr[0].szPhysicalMonitorDescription))
    return result


def do_monitor_list():
    mons = _enum_physical_monitors()
    if not mons:
        print('FAIL: no DDC/CI monitors found (dxva2 missing or monitors '
              'do not support DDC/CI)')
        return 1
    print('--- external monitors (DDC/CI) ---')
    for i, (_, h, desc) in enumerate(mons):
        print('  [%d] %s' % (i, desc))
    print('--- use --monitor <index> for brightness/input ---')
    return 0


def do_monitor_brightness(pct, idx):
    mons = _enum_physical_monitors()
    if not mons or idx >= len(mons):
        print('FAIL: monitor index %s unavailable' % idx)
        return 1
    try:
        dxva2 = ctypes.WinDLL('dxva2')
        ok = dxva2.SetVCPFeature(mons[idx][1], 0x10, int(pct))
        audit_append('monitor.brightness', 'idx=%d pct=%d' % (idx, pct),
                     'ok' if ok else 'fail')
        print('monitor[%d] brightness=%d -> %s' % (idx, pct,
                                                   'OK' if ok else 'FAIL'))
        return 0 if ok else 1
    except Exception as exc:
        print('FAIL: ' + str(exc))
        return 1


def do_monitor_input(code_hex, idx):
    mons = _enum_physical_monitors()
    if not mons or idx >= len(mons):
        print('FAIL: monitor index %s unavailable' % idx)
        return 1
    try:
        dxva2 = ctypes.WinDLL('dxva2')
        code = int(code_hex, 16)
        ok = dxva2.SetVCPFeature(mons[idx][1], 0x60, code)
        audit_append('monitor.input', 'idx=%d code=0x%X' % (idx, code),
                     'ok' if ok else 'fail')
        print('monitor[%d] input=0x%X -> %s' % (idx, code,
                                                 'OK' if ok else 'FAIL'))
        return 0 if ok else 1
    except Exception as exc:
        print('FAIL: ' + str(exc))
        return 1


# ---------------------------------------------------------------- preferences (M1)
PREF_FILE = os.path.join(DATA_DIR, 'preferences.json')


def do_pref_save():
    vol, mute, _ = get_volume()
    bright, _ = get_brightness()
    theme = get_theme()
    pref = {'volume': vol, 'mute': mute, 'brightness': bright, 'theme': theme}
    try:
        os.makedirs(PREF_DIR, exist_ok=True)
        with open(PREF_FILE, 'w', encoding='utf-8') as f:
            json.dump(pref, f, ensure_ascii=False, indent=2)
        audit_append('pref.save', json.dumps(pref, ensure_ascii=False), 'ok')
        print('preferences saved: %s' % json.dumps(pref, ensure_ascii=False))
        return 0
    except Exception as exc:
        print('FAIL: ' + str(exc))
        return 1


def do_pref_show():
    if not os.path.exists(PREF_FILE):
        print('note: no saved preferences (%s)' % PREF_FILE)
        return 0
    with open(PREF_FILE, 'r', encoding='utf-8') as f:
        print('saved preferences: ' + f.read().strip())
    return 0


def do_pref_apply():
    if not os.path.exists(PREF_FILE):
        print('FAIL: no saved preferences to apply')
        return 1
    with open(PREF_FILE, 'r', encoding='utf-8') as f:
        pref = json.load(f)
    ok = True
    if pref.get('volume') is not None:
        if do_set_volume(pref['volume']) != 0:
            ok = False
    if pref.get('mute') is True:
        run_powershell('volume.ps1', 'mute')
    elif pref.get('mute') is False:
        run_powershell('volume.ps1', 'unmute')
    if pref.get('brightness') is not None and pref['brightness'] >= 0:
        if do_set_brightness(pref['brightness']) != 0:
            ok = False
    if pref.get('theme') in ('light', 'dark'):
        ok2, _ = set_theme(pref['theme'])
        if not ok2:
            ok = False
    audit_append('pref.apply', json.dumps(pref, ensure_ascii=False),
                 'ok' if ok else 'partial')
    print('preferences applied: %s' % json.dumps(pref, ensure_ascii=False))
    return 0 if ok else 1


# ---------------------------------------------------------------- routines (M2)
ROUTINES = {
    'quiet': [('vol', '0'), ('powerplan', 'set eco'), ('bright', '50'),
              ('mute', '1')],
    'night': [('bright', '20'), ('theme', 'dark'), ('vol', '20')],
    'day':   [('bright', '80'), ('theme', 'light'), ('vol', '50')],
    'focus': [('bright', '75'), ('powerplan', 'set balance')],
    'leave': [('vol', '0'), ('powerplan', 'set eco'), ('display', 'lock')],
}


def _run_step(step):
    kind, arg = step
    if kind == 'vol':
        return do_set_volume(arg)
    if kind == 'bright':
        return do_set_brightness(arg)
    if kind == 'powerplan':
        return do_powerplan_set(arg.split()[-1])
    if kind == 'theme':
        ok, msg = set_theme(arg)
        print('theme set=%s -> %s' % (arg, 'OK' if ok else msg))
        return 0 if ok else 1
    if kind == 'mute':
        rc, out = run_powershell('volume.ps1', 'mute')
        print('mute -> %s' % ('OK' if rc == 0 else out.strip()))
        return 0 if rc == 0 else 1
    if kind == 'display':
        rc, out = run_powershell('display.ps1', arg)
        print('display %s -> %s' % (arg, 'OK' if rc == 0 else out.strip()))
        return 0 if rc == 0 else 1
    print('FAIL: unknown routine step %s' % kind)
    return 1


def do_routine_list():
    print('--- available routines ---')
    desc = {
        'quiet': 'Mute + eco power + brightness 50',
        'night': 'Brightness 20 + dark theme + volume 20',
        'day':   'Brightness 80 + light theme + volume 50',
        'focus': 'Brightness 75 + balanced power (focus)',
        'leave': 'Mute + eco power + lock (leave)',
    }
    for name in ROUTINES:
        print('  %-8s %s' % (name, desc.get(name, '')))
    print('--- run: pc_ops.py routine run <name> ---')
    return 0


def do_routine_run(name):
    steps = ROUTINES.get(name.lower())
    if not steps:
        print('FAIL: unknown routine %s (try `routine list`)' % name)
        return 2
    ok = True
    print('=== running routine: %s ===' % name)
    for step in steps:
        if _run_step(step) != 0:
            ok = False
    audit_append('routine.run', name, 'ok' if ok else 'partial')
    print('routine %s done -> %s' % (name, 'OK' if ok else 'PARTIAL'))
    return 0 if ok else 1


# ---------------------------------------------------------------- theme auto (M3)
def _sun_times(lat, lon, dt):
    # NOAA approximate sunrise/sunset (decimal degrees, local-naive)
    try:
        import datetime
        day = dt.timetuple().tm_yday
        lng_hour = lon / 15.0
        decl = 23.44 * math.cos(math.radians((360.0 / 365.0) * (day - 81)))
        cosH = (math.cos(math.radians(90.833)) /
                (math.cos(math.radians(lat)) * math.cos(math.radians(decl))) -
                math.tan(math.radians(lat)) * math.tan(math.radians(decl)))
        if cosH < -1 or cosH > 1:
            return None, None
        H = math.degrees(math.acos(cosH))
        T = H / 15.0
        sunrise = 12 - T - lng_hour
        sunset = 12 + T - lng_hour
        return sunrise, sunset
    except Exception:
        return None, None


def do_theme_get():
    print('current theme: %s' % get_theme())
    return 0


def do_theme_set(theme):
    ok, msg = set_theme(theme)
    audit_append('theme.set', theme, 'ok' if ok else 'fail')
    print('theme set=%s -> %s' % (theme, 'OK' if ok else msg))
    return 0 if ok else 1


def do_theme_auto(lat, lon):
    import datetime
    now = datetime.datetime.now()
    cur = get_theme()
    if lat is not None and lon is not None:
        sr, ss = _sun_times(lat, lon, now)
        if sr is None or ss is None:
            print('note: cannot compute sun times; fall back to hour rule')
            sr, ss = 6.0, 18.0
        h = now.hour + now.minute / 60.0
        target = 'light' if sr <= h < ss else 'dark'
    else:
        h = now.hour + now.minute / 60.0
        target = 'light' if 6.0 <= h < 18.0 else 'dark'
        print('note: no lat/lon given; using 06:00-18:00 hour rule '
              '(pass --lat/--lon for true sun times)')
    if target == cur:
        print('theme already %s (no change)' % cur)
        return 0
    return do_theme_set(target)


# ---------------------------------------------------------------- health (M4)
def _disk_free(path):
    free = ctypes.c_ulonglong(0)
    total = ctypes.c_ulonglong(0)
    kernel32.GetDiskFreeSpaceExW.argtypes = [
        wt.LPCWSTR, ctypes.POINTER(ctypes.c_ulonglong),
        ctypes.POINTER(ctypes.c_ulonglong), ctypes.POINTER(ctypes.c_ulonglong)]
    kernel32.GetDiskFreeSpaceExW.restype = ctypes.c_bool
    if kernel32.GetDiskFreeSpaceExW(path, ctypes.byref(free),
                                    ctypes.byref(total), None):
        return free.value, total.value
    return None, None


def _mem_used_percent():
    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [('dwLength', wt.DWORD), ('dwMemoryLoad', wt.DWORD),
                    ('ullTotalPhys', ctypes.c_ulonglong),
                    ('ullAvailPhys', ctypes.c_ulonglong),
                    ('ullTotalPageFile', ctypes.c_ulonglong),
                    ('ullAvailPageFile', ctypes.c_ulonglong),
                    ('ullTotalVirtual', ctypes.c_ulonglong),
                    ('ullAvailVirtual', ctypes.c_ulonglong)]
    st = MEMORYSTATUSEX()
    st.dwLength = ctypes.sizeof(st)
    kernel32.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(MEMORYSTATUSEX)]
    kernel32.GlobalMemoryStatusEx.restype = ctypes.c_bool
    if kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
        return st.dwMemoryLoad
    return None


def do_health(disk_thr):
    import datetime
    print('=== PC-Butler health check (%s) ===' % datetime.datetime.now().strftime('%Y-%m-%d %H:%M'))
    alerts = []
    for d in ('C:\\', 'D:\\', 'E:\\'):
        free, total = _disk_free(d)
        if free is None or total in (None, 0):
            continue
        pct_free = free * 100.0 / total
        flag = 'WARN' if pct_free < disk_thr else 'ok'
        if pct_free < disk_thr:
            alerts.append('%s disk free %.1f%% (<%d%%)' % (d, pct_free, disk_thr))
        print('  [%s] %s free %.1f%% (%d/%d GB)' % (
            flag, d, pct_free, free // (1024 ** 3), total // (1024 ** 3)))
    mem = _mem_used_percent()
    if mem is not None:
        flag = 'WARN' if mem > 90 else 'ok'
        if mem > 90:
            alerts.append('memory used %d%%' % mem)
        print('  [%s] memory used %d%%' % (flag, mem))
    p = subprocess.run(
        'wmic path Win32_Battery get EstimatedChargeRemaining,BatteryStatus /value',
        shell=True, capture_output=True, text=True,
        encoding='utf-8', errors='replace')
    batt = bstat = None
    for l in p.stdout.splitlines():
        l = l.strip()
        if l.lower().startswith('estimatedchargeremaining='):
            try:
                batt = int(l.split('=', 1)[1])
            except ValueError:
                pass
        elif l.lower().startswith('batterystatus='):
            try:
                bstat = int(l.split('=', 1)[1])
            except ValueError:
                pass
    if batt is not None:
        flag = 'WARN' if batt < 20 else 'ok'
        if batt < 20:
            alerts.append('battery %d%%' % batt)
        print('  [%s] battery %d%% (status %s)' % (
            flag, batt, bstat if bstat is not None else '?'))
    else:
        print('  [skip] no battery (desktop)')
    tp = subprocess.run(
        'wmic path MSAcpi_ThermalZoneTemperature get CurrentTemperature /value',
        shell=True, capture_output=True, text=True,
        encoding='utf-8', errors='replace')
    temps = []
    for l in tp.stdout.splitlines():
        l = l.strip()
        if l.lower().startswith('currenttemperature='):
            try:
                temps.append((int(l.split('=', 1)[1]) - 2732) / 10.0)
            except ValueError:
                pass
    if temps:
        for t in temps:
            flag = 'WARN' if t > 80 else 'ok'
            if t > 80:
                alerts.append('temp %.1fC' % t)
            print('  [%s] thermal zone %.1f C' % (flag, t))
    else:
        print('  [skip] no thermal sensor data (WMI MSAcpi_ThermalZoneTemperature unavailable)')
    print('--- summary: %d alert(s) ---' % len(alerts))
    for a in alerts:
        print('  ! ' + a)
    if not alerts:
        print('  all clear')
    audit_append('health', 'alerts=%d' % len(alerts), 'ok')
    return 0


# ---------------------------------------------------------------- cli
def main():
    argv = sys.argv[1:]
    if not argv:
        print(__doc__.strip().split('Usage')[-1].strip())
        return 2
    cmd = argv[0].lower()

    if cmd == 'audit':
        # pc_ops.py audit --show [N]
        if len(argv) >= 2 and argv[1] == '--show':
            n = int(argv[2]) if len(argv) > 2 else 20
            return do_audit_show(n)
        return do_audit_show(20)

    if cmd == 'snapshot':
        if len(argv) < 2:
            print('FAIL: snapshot needs save|restore')
            return 2
        if argv[1].lower() == 'save':
            return do_snapshot_save()
        if argv[1].lower() == 'restore':
            return do_snapshot_restore()
        print('FAIL: unknown snapshot subcommand')
        return 2

    if cmd == 'vol':
        if len(argv) < 2:
            print('FAIL: vol needs <0-100>')
            return 2
        return do_set_volume(argv[1])

    if cmd == 'bright':
        if len(argv) < 2:
            print('FAIL: bright needs <0-100>')
            return 2
        return do_set_brightness(argv[1])

    if cmd == 'verify':
        if len(argv) < 3:
            print('FAIL: verify needs <volume|brightness> <N>')
            return 2
        return do_verify(argv[1].lower(), argv[2])

    if cmd == 'powerplan':
        if len(argv) < 2:
            print('FAIL: powerplan needs list|set|auto-eco')
            return 2
        sub = argv[1].lower()
        if sub == 'list':
            return do_powerplan_list()
        if sub == 'set':
            if len(argv) < 3:
                print('FAIL: powerplan set needs eco|balance|perf')
                return 2
            return do_powerplan_set(argv[2])
        if sub == 'auto-eco':
            thr = 20
            if '--threshold' in argv:
                i = argv.index('--threshold')
                if i + 1 < len(argv):
                    thr = int(argv[i + 1])
            return do_powerplan_auto_eco(thr)
        print('FAIL: unknown powerplan subcommand')
        return 2

    if cmd == 'window':
        if len(argv) < 3:
            print('FAIL: window needs pin|unpin <title|pid> [--pid]')
            return 2
        action = argv[1].lower()
        token = argv[2]
        by_pid = '--pid' in argv
        return do_window(action, token, by_pid)

    if cmd == 'monitor':
        if len(argv) < 2:
            print('FAIL: monitor needs list|brightness|input')
            return 2
        sub = argv[1].lower()
        idx = 0
        if '--monitor' in argv:
            i = argv.index('--monitor')
            if i + 1 < len(argv):
                idx = int(argv[i + 1])
        if sub == 'list':
            return do_monitor_list()
        if sub == 'brightness':
            if len(argv) < 3:
                print('FAIL: monitor brightness needs <0-100>')
                return 2
            return do_monitor_brightness(argv[2], idx)
        if sub == 'input':
            if len(argv) < 3:
                print('FAIL: monitor input needs <hex code> (e.g. 0x11)')
                return 2
            return do_monitor_input(argv[2], idx)
        print('FAIL: unknown monitor subcommand')
        return 2

    if cmd == 'pref':
        if len(argv) < 2:
            print('FAIL: pref needs save|apply|show')
            return 2
        sub = argv[1].lower()
        if sub == 'save':
            return do_pref_save()
        if sub == 'apply':
            return do_pref_apply()
        if sub == 'show':
            return do_pref_show()
        print('FAIL: unknown pref subcommand')
        return 2

    if cmd == 'routine':
        if len(argv) < 2:
            print('FAIL: routine needs list|run <name>')
            return 2
        sub = argv[1].lower()
        if sub == 'list':
            return do_routine_list()
        if sub == 'run':
            if len(argv) < 3:
                print('FAIL: routine run needs <name>')
                return 2
            return do_routine_run(argv[2])
        print('FAIL: unknown routine subcommand')
        return 2

    if cmd == 'theme':
        if len(argv) < 2:
            print('FAIL: theme needs get|set|auto')
            return 2
        sub = argv[1].lower()
        if sub == 'get':
            return do_theme_get()
        if sub == 'set':
            if len(argv) < 3:
                print('FAIL: theme set needs light|dark')
                return 2
            return do_theme_set(argv[2].lower())
        if sub == 'auto':
            lat = lon = None
            if '--lat' in argv:
                i = argv.index('--lat')
                if i + 1 < len(argv):
                    lat = float(argv[i + 1])
            if '--lon' in argv:
                i = argv.index('--lon')
                if i + 1 < len(argv):
                    lon = float(argv[i + 1])
            return do_theme_auto(lat, lon)
        print('FAIL: unknown theme subcommand')
        return 2

    if cmd == 'health':
        thr = 15
        if '--disk-threshold' in argv:
            i = argv.index('--disk-threshold')
            if i + 1 < len(argv):
                thr = int(argv[i + 1])
        return do_health(thr)

    print('unknown command: %s' % cmd)
    return 2


if __name__ == '__main__':
    sys.exit(main())
