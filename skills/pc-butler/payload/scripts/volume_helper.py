# PC-Butler: 音量控制 Python 回退实现（用于 Add-Type 被安全策略拦截的环境）
# 依赖 pycaw（comtypes）。支持: get / set / mute / unmute / up / down
import sys

from pycaw.pycaw import AudioUtilities


def get_volume():
    return AudioUtilities.GetSpeakers().EndpointVolume


def main():
    action = sys.argv[1] if len(sys.argv) > 1 else "get"
    vol = get_volume()

    if action == "get":
        level = int(vol.GetMasterVolumeLevelScalar() * 100)
        muted = bool(vol.GetMute())
        print("volume={} mute={}".format(level, str(muted).lower()))

    elif action == "set":
        lvl = max(0, min(100, int(sys.argv[2])))
        vol.SetMasterVolumeLevelScalar(lvl / 100.0, None)
        if vol.GetMute():
            vol.SetMute(0, None)
        print("volume={} mute=false".format(lvl))

    elif action == "mute":
        vol.SetMute(1, None)
        print("volume=muted")

    elif action == "unmute":
        vol.SetMute(0, None)
        print("volume=unmuted")

    elif action == "up":
        inc = max(1, min(100, int(sys.argv[2]))) if len(sys.argv) > 2 else 10
        cur = int(vol.GetMasterVolumeLevelScalar() * 100)
        new = min(100, cur + inc)
        vol.SetMasterVolumeLevelScalar(new / 100.0, None)
        if vol.GetMute():
            vol.SetMute(0, None)
        print("volume={}".format(new))

    elif action == "down":
        dec = max(1, min(100, int(sys.argv[2]))) if len(sys.argv) > 2 else 10
        cur = int(vol.GetMasterVolumeLevelScalar() * 100)
        new = max(0, cur - dec)
        vol.SetMasterVolumeLevelScalar(new / 100.0, None)
        print("volume={}".format(new))

    else:
        print("usage: volume_helper.py <get|set|mute|unmute|up|down> [value]")


if __name__ == "__main__":
    main()
