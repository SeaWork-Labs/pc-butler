# PC-Butler: Media Control Script (play/pause/next/prev/volume-per-app)
param(
    [Parameter(Position=0)]
    [string]$Command = "",
    [string]$App = ""
)

Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public class MediaKey {
    [DllImport("user32.dll")]
    public static extern void keybd_event(byte bVk, byte bScan, uint dwFlags, UIntPtr dwExtraInfo);
    public const byte VK_MEDIA_PLAY_PAUSE = 0xB3;
    public const byte VK_MEDIA_NEXT_TRACK = 0xB0;
    public const byte VK_MEDIA_PREV_TRACK = 0xB1;
    public const byte VK_VOLUME_MUTE = 0xAD;
    public const byte VK_VOLUME_UP = 0xAF;
    public const byte VK_VOLUME_DOWN = 0xAE;
    public const uint KEYEVENTF_KEYUP = 0x0002;
    public static void Press(byte key) {
        keybd_event(key, 0, 0, UIntPtr.Zero);
        keybd_event(key, 0, KEYEVENTF_KEYUP, UIntPtr.Zero);
    }
}
"@ -ErrorAction SilentlyContinue

switch ($Command.ToLower()) {
    "play" { [MediaKey]::Press([MediaKey]::VK_MEDIA_PLAY_PAUSE); Write-Output "media=play_pause" }
    "pause" { [MediaKey]::Press([MediaKey]::VK_MEDIA_PLAY_PAUSE); Write-Output "media=play_pause" }
    "next" { [MediaKey]::Press([MediaKey]::VK_MEDIA_NEXT_TRACK); Write-Output "media=next" }
    "prev" { [MediaKey]::Press([MediaKey]::VK_MEDIA_PREV_TRACK); Write-Output "media=prev" }
    "stop" {
        # SMC command to stop - use SendKeys as fallback
        $wshell = New-Object -ComObject WScript.Shell
        Write-Output "media=stop (not standard key)"
    }
    "nowplaying" {
        # Try to get media info from Windows
        try {
            # Only check main processes (not sub-processes like webview2)
        $mediaNames = @('spotify.exe','cloudmusic.exe','foobar2000.exe','aimp.exe','vlc.exe','NeteaseMusic.exe','QQMusic.exe','KwMusic.exe')
        $found = @()
        foreach ($mn in $mediaNames) {
            $p = Get-Process -Name $mn.Replace('.exe','') -ErrorAction SilentlyContinue | Select-Object -First 1
            if ($p) { $found += $p.Name }
        }
        if ($found) {
            Write-Output "playing=$($found -join ',')"
        } else {
            Write-Output "playing=none detected"
        }
        } catch {
            Write-Output "playing=unknown"
        }
    }
    default {
        Write-Output "usage: media.ps1 <play|pause|next|prev|stop|nowplaying>"
        Write-Output "  play          play/pause toggle"
        Write-Output "  pause         play/pause toggle"
        Write-Output "  next          next track"
        Write-Output "  prev          previous track"
        Write-Output "  nowplaying    detect running media players"
    }
}
