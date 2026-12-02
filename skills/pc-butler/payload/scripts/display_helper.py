# PC-Butler: 显示/电源控制 Python 回退实现（用于 rundll32 / Add-Type 被安全策略拦截的环境）
# 仅依赖标准库 ctypes。支持: lock / off / sleep / hibernate
import sys

import ctypes


def lock():
    ctypes.windll.user32.LockWorkStation()
    print("display=locked")


def monitor_off():
    HWND_BROADCAST = 0xFFFF
    WM_SYSCOMMAND = 0x0112
    SC_MONITORPOWER = 0xF170
    # PostMessageW 异步广播：不等待各窗口处理，避免 SendMessageW 在
    # 多窗口环境下同步阻塞导致命令挂起（曾致 WorkBuddy 调用卡死）。
    ctypes.windll.user32.PostMessageW(
        HWND_BROADCAST, WM_SYSCOMMAND, SC_MONITORPOWER, 2
    )
    print("display=off")


def sleep():
    # SetSuspendState(Hibernate=0, ForceCritical=1, DisableWakeEvent=0)
    ctypes.windll.powrprof.SetSuspendState(0, 1, 0)
    print("display=sleep")


def hibernate():
    ctypes.windll.powrprof.SetSuspendState(1, 1, 0)
    print("display=hibernate")


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "lock":
        lock()
    elif cmd == "off":
        monitor_off()
    elif cmd == "sleep":
        sleep()
    elif cmd == "hibernate":
        hibernate()
    else:
        print("usage: display_helper.py <lock|off|sleep|hibernate>")


if __name__ == "__main__":
    main()
