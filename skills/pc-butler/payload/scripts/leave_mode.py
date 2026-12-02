# leave_mode.py - PC-Butler "leave mode" (下班不关机模式)
# ASCII only.
#
# What it does:
#   1) Kill a curated list of non-essential user apps via Win32 API
#      (no subprocess -> sandbox-safe, unlike taskkill/shutdown).
#   2) Set power policy: monitor off after 1 min, host never sleep/hibernate,
#      switch to power-saver scheme.
#   3) Turn off the three keyboard LEDs (NumLock/CapsLock/ScrollLock, only if
#      currently lit), lock the workstation, turn off the monitor.
#      Host stays RUNNING.
#
# Usage:
#   leave_mode.py                  normal run
#   leave_mode.py --dry-run        list targets, do nothing destructive
#   leave_mode.py --include-office also kill WPS/Office (data-loss risk)

import ctypes
import ctypes.wintypes as wt
import subprocess
import sys
import time
import os

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

KILL_LIST = {
    "DingTalk", "dingpan_sync", "Weixin", "WeChatAppEx",
    "msedge", "chrome", "firefox", "QQBrowser", "360se", "360chrome",
    "ima.copilot", "Everything",
    "crashpad_handler", "crashpad_handler_bugly",
    # JD / 京麦 / 咚咚 前端与工作台（非守护）
    "JMWorkStation", "jdm_dd_workbench", "JMControlCenter", "JMCefSubProcess",
    "jdwb_cef_subprocess", "JDCrashHandler", "JMHttpDnsService",
    # JD 登录态/安全守护（用户 2026-10-10 确认下班一并清理）
    "JdHostagent", "JdHostagent64", "JdHostsafe", "JMCoreService",
}
# Office / WPS kept by default for data-safety; opt-in via --include-office
OFFICE_LIST = {"wps", "et", "wpp", "Excel", "WINWORD", "POWERPNT", "OUTLOOK"}
# Defensive: never touch these even if somehow matched (system / self / security)
PROTECTED = {
    "WorkBuddy", "node", "powershell", "bash", "cmd", "conhost",
    "HipsDaemon", "HipsTray", "wsctrlsvc", "sysmon",
    "System", "Idle", "csrss", "wininit", "services", "lsass", "svchost",
    "explorer", "dwm", "audiodg", "fontdrvhost", "SearchUI", "RuntimeBroker",
    "MsMpEng", "NisSrv", "WmiPrvSE", "spoolsv", "dllhost", "smss",
    "taskhostw", "registry", "MemoryCompression", "ctfmon", "sihost",
}
POWERSAVER_GUID = "a1841308-3541-4fab-bc81-f71556f20b4a"

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)

TH32CS_SNAPPROCESS = 0x00000002
PROCESS_TERMINATE = 0x0001
PROCESS_QUERY_INFORMATION = 0x0400


class ULONG_PTR(ctypes.c_uint64):
    pass


class PROCESSENTRY32A(ctypes.Structure):
    _fields_ = [
        ("dwSize", wt.DWORD),
        ("cntUsage", wt.DWORD),
        ("th32ProcessID", wt.DWORD),
        ("th32DefaultHeapID", ULONG_PTR),
        ("th32ModuleID", wt.DWORD),
        ("cntThreads", wt.DWORD),
        ("th32ParentProcessID", wt.DWORD),
        ("pcPriClassBase", wt.LONG),
        ("dwFlags", wt.DWORD),
        ("szExeFile", ctypes.c_char * 260),
    ]


# API declarations - ANSI (A) variant. The W variant intermittently returned
# an empty snapshot inside the WorkBuddy Bash subprocess (observed 2026-10-10:
# "KILL: nothing matched" while DingTalk/msedge were clearly running). The A
# variant enumerates reliably here. th32DefaultHeapID uses ULONG_PTR so the
# struct layout matches the OS (a 4-byte field would misalign szExeFile).
kernel32.CreateToolhelp32Snapshot.argtypes = (wt.DWORD, wt.DWORD)
kernel32.CreateToolhelp32Snapshot.restype = wt.HANDLE
kernel32.Process32First.argtypes = (wt.HANDLE, ctypes.POINTER(PROCESSENTRY32A))
kernel32.Process32First.restype = wt.BOOL
kernel32.Process32Next.argtypes = (wt.HANDLE, ctypes.POINTER(PROCESSENTRY32A))
kernel32.Process32Next.restype = wt.BOOL
kernel32.CloseHandle.argtypes = (wt.HANDLE,)
kernel32.CloseHandle.restype = wt.BOOL
kernel32.OpenProcess.argtypes = (wt.DWORD, wt.BOOL, wt.DWORD)
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.TerminateProcess.argtypes = (wt.HANDLE, wt.UINT)
kernel32.TerminateProcess.restype = wt.BOOL
kernel32.GetCurrentProcessId.argtypes = ()
kernel32.GetCurrentProcessId.restype = wt.DWORD

user32.GetKeyState.argtypes = (ctypes.c_int,)
user32.GetKeyState.restype = ctypes.c_short
user32.keybd_event.argtypes = (wt.BYTE, wt.BYTE, wt.DWORD, ULONG_PTR)
user32.keybd_event.restype = None
user32.LockWorkStation.argtypes = ()
user32.LockWorkStation.restype = wt.BOOL
user32.PostMessageW.argtypes = (wt.HWND, wt.UINT, wt.UINT, wt.LONG)
user32.PostMessageW.restype = wt.BOOL


def enum_processes():
    procs = []
    snapshot = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snapshot == wt.HANDLE(-1).value:
        return procs
    entry = PROCESSENTRY32A()
    entry.dwSize = ctypes.sizeof(PROCESSENTRY32A)
    if kernel32.Process32First(snapshot, ctypes.byref(entry)):
        while True:
            # szExeFile is a CHAR buffer; decode with the host codepage (gbk).
            raw = bytes(entry.szExeFile)
            try:
                name = raw.split(b"\x00", 1)[0].decode("gbk", "ignore")
            except Exception:
                name = ""
            # strip ".exe" so it matches KILL_LIST/PROTECTED (no extension)
            if name.lower().endswith(".exe"):
                name = name[:-4]
            procs.append((entry.th32ProcessID, entry.th32ParentProcessID, name))
            if not kernel32.Process32Next(snapshot, ctypes.byref(entry)):
                break
    kernel32.CloseHandle(snapshot)
    return procs


def collect_targets(include_office):
    procs = enum_processes()
    by_pid = {p[0]: p for p in procs}
    kill_names = set(KILL_LIST)
    if include_office:
        kill_names |= set(OFFICE_LIST)
    # case-insensitive matching (Windows exe names are case-insensitive)
    kill_lower = {k.lower() for k in kill_names}
    prot_lower = {p.lower() for p in PROTECTED}
    root_pids = [pid for (pid, ppid, name) in procs
                 if name.lower() in kill_lower and name.lower() not in prot_lower]
    children = {}
    for (pid, ppid, name) in procs:
        children.setdefault(ppid, []).append(pid)
    targets = set(root_pids)
    stack = list(root_pids)
    while stack:
        cur = stack.pop()
        for ch in children.get(cur, []):
            if ch not in targets:
                targets.add(ch)
                stack.append(ch)
    my_pid = kernel32.GetCurrentProcessId()
    final = []
    for pid in targets:
        p = by_pid.get(pid)
        if not p:
            continue
        name = p[2]
        if name.lower() in prot_lower:
            continue
        if pid == my_pid:
            continue
        if pid <= 4:
            continue
        final.append((pid, name))
    return final


def terminate_pid(pid):
    h = kernel32.OpenProcess(PROCESS_TERMINATE | PROCESS_QUERY_INFORMATION,
                            False, pid)
    if not h:
        return False
    ok = kernel32.TerminateProcess(h, 0)
    kernel32.CloseHandle(h)
    return bool(ok)


def do_kill(include_office, dry_run):
    targets = collect_targets(include_office)
    if not targets:
        print("KILL: nothing matched (no non-essential apps running)")
        return
    for pid, name in sorted(targets, key=lambda x: x[0]):
        if dry_run:
            print("DRYRUN would kill: %s pid=%d" % (name, pid))
        else:
            ok = terminate_pid(pid)
            print(("KILLED: %s pid=%d" if ok else "FAIL: %s pid=%d")
                  % (name, pid))


def set_power_policy(dry_run):
    cmds = [
        ["powercfg", "/setactive", POWERSAVER_GUID],
        ["powercfg", "/change", "monitor-timeout-ac", "1"],
        ["powercfg", "/change", "standby-timeout-ac", "0"],
        ["powercfg", "/change", "hibernate-timeout-ac", "0"],
    ]
    for c in cmds:
        if dry_run:
            print("DRYRUN would run: " + " ".join(c))
            continue
        try:
            r = subprocess.run(c, capture_output=True, text=True, timeout=15)
            print("POWER: " + " ".join(c) + " rc=%d" % r.returncode)
        except Exception as e:
            print("POWER_FAIL: " + " ".join(c) + " -> " + str(e))


def set_keyboard_leds_off():
    # Turn OFF the three toggle keyboard LEDs (NumLock / CapsLock / ScrollLock)
    # if currently lit. Each key is a toggle: we only send the key event when
    # the light is ON, so an already-off light is never turned on. LED state is
    # read from GetKeyState's low bit (1 = toggled/on for these keys). Scancodes
    # (0x45/0x3A/0x46) are passed so the physical LED updates correctly.
    leds = [
        ("NUMLOCK", 0x90, 0x45),     # VK_NUMLOCK,  scan 0x45
        ("CAPSLOCK", 0x14, 0x3A),    # VK_CAPITAL,  scan 0x3A
        ("SCROLLLOCK", 0x91, 0x46),  # VK_SCROLL,   scan 0x46
    ]
    for label, vk, scan in leds:
        on = (user32.GetKeyState(vk) & 1) != 0
        if on:
            user32.keybd_event(vk, scan, 0, 0)   # keydown
            user32.keybd_event(vk, scan, 2, 0)   # KEYEVENTF_KEYUP
            print("%s_TURNED_OFF" % label)
        else:
            print("%s_ALREADY_OFF" % label)


def lock_and_monitor_off():
    HWND_BROADCAST = 0xFFFF
    WM_SYSCOMMAND = 0x0112
    SC_MONITORPOWER = 0xF170
    MONITOR_OFF = 2
    # A DETACHED child (spawned by spawn_lock_off) loses its association with the
    # interactive window station (Winsta0\Default), which is why LockWorkStation
    # returned 1 but never actually locked the session (verified 2026-10-09/10:
    # screen stayed unlocked). Re-attach to Winsta0\Default so the API hits the
    # interactive desktop. Order: LOCK FIRST -> 0.5s (password prompt visible)
    # -> monitor off (PostMessageW, async, no block).
    try:
        user32.OpenWindowStationW.argtypes = (wt.LPCWSTR, wt.BOOL, wt.DWORD)
        user32.OpenWindowStationW.restype = wt.HANDLE
        user32.SetProcessWindowStation.argtypes = (wt.HANDLE,)
        user32.SetProcessWindowStation.restype = wt.BOOL
        user32.OpenDesktopW.argtypes = (wt.LPCWSTR, wt.DWORD, wt.BOOL, wt.DWORD)
        user32.OpenDesktopW.restype = wt.HANDLE
        user32.SetThreadDesktop.argtypes = (wt.HANDLE,)
        user32.SetThreadDesktop.restype = wt.BOOL
        ws = user32.OpenWindowStationW("WinSta0", 0, 0x000F0000)
        if ws:
            user32.SetProcessWindowStation(ws)
        desk = user32.OpenDesktopW("Default", 0, 0, 0x01FF)
        if desk:
            user32.SetThreadDesktop(desk)
    except Exception:
        pass
    user32.LockWorkStation()
    print("LOCK_SENT")
    time.sleep(0.5)
    user32.PostMessageW(HWND_BROADCAST, WM_SYSCOMMAND, SC_MONITORPOWER,
                        MONITOR_OFF)
    print("MONITOR_OFF_SENT")


def spawn_lock_off():
    # DETACHED PowerShell running display.ps1 lockoff.
    #  - DETACHED_PROCESS lets it survive WorkBuddy's cleanup of the Bash
    #    command tree, so python exits 0 and the lock action still fires.
    #  - PowerShell hosts the interactive window station (Winsta0\Default), so
    #    LockWorkStation actually locks the session (standalone "锁屏" via
    #    display.ps1 lock verified reliable; a DETACHED *python* child returned
    #    1 but never locked because it lost the window-station association).
    try:
        subprocess.Popen(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", os.path.join(SCRIPT_DIR, "display.ps1"), "lockoff"],
            creationflags=0x00000008,  # DETACHED_PROCESS
            close_fds=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        pass


def main():
    args = sys.argv[1:]
    dry_run = "--dry-run" in args
    include_office = "--include-office" in args
    kill_only = "--kill-only" in args
    print("=== PC-Butler LEAVE MODE ===")
    if dry_run:
        print("(dry-run: no destructive action)")
    do_kill(include_office, dry_run)
    set_power_policy(dry_run)
    if dry_run:
        print("DRYRUN: skip lock/monitor/numlock")
    elif kill_only:
        set_keyboard_leds_off()
        sys.stdout.flush()
        print("KILL_ONLY: lock/monitor skipped (processes killed above)")
    else:
        set_keyboard_leds_off()
        sys.stdout.flush()
        spawn_lock_off()
    print("=== DONE ===")


if __name__ == "__main__":
    main()
