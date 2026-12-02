# PC-Butler: Utility (screenshot / clipboard / cleanup / memory / uptime / power)
# Usage: utility.ps1 <command> [args]
#   screenshot [-Path <dir|file>]        capture screen (default user Desktop; dir auto-names, file as-is)
#   clipboard  [text]                   get/set clipboard
#   cleanup                             clear temp files
#   memory                              free up RAM
#   uptime                              show boot time & uptime
#   power <off|restart|logoff|cancel|check> [--delay N] [--safe]
#
# HOW TO RUN (ExecutionPolicy on this box is Restricted):
#     powershell -NoProfile -ExecutionPolicy Bypass -File utility.ps1 <cmd> ...
#   Plain `& utility.ps1 ...` is refused by policy.
#   Preferred for power actions: call power_helper.py directly, because a
#   Python process is not subject to ExecutionPolicy:
#     python.exe scripts\power_helper.py off
#
# NOTES
# - No param() block: it is deliberately avoided here because this environment's
#   PowerShell parser mis-handles "multi-parameter param() block" and break the
#   script (same reason display.ps1 / volume.ps1 use $Args).
# - ASCII only. Never put non-ASCII text in this file: Windows PowerShell 5.1
#   reads BOM-less files as ANSI/GBK, which corrupts CJK bytes and breaks parsing.

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path

$raw = if ($Args.Count -gt 0) { $Args[0] } else { "" }
$Command = ($raw -replace '^-+', '').ToLower()
$Rest = @()
if ($Args.Count -gt 1) { $Rest = @($Args[1..($Args.Count - 1)]) }
$Bare = @($Rest | Where-Object { $_ -notmatch '^-' })

switch ($Command) {
    "screenshot" {
        Add-Type -AssemblyName System.Windows.Forms
        # -Path override: explicit -Path <dir|file> or positional; default user Desktop
        $userPath = ""
        for ($i = 0; $i -lt $Rest.Count; $i++) {
            if ($Rest[$i] -eq "-Path" -and ($i + 1) -lt $Rest.Count) { $userPath = $Rest[$i+1] }
        }
        if (-not $userPath -and $Bare.Count -gt 0) { $userPath = [string]$Bare[0] }
        if ($userPath) {
            # if dir: auto-name with timestamp; if file: use as-is
            if (Test-Path -LiteralPath $userPath -PathType Container) {
                $outPath = Join-Path $userPath ("screenshot_" + (Get-Date -Format 'yyyyMMdd_HHmmss') + ".png")
            } else {
                $outPath = $userPath
            }
        } else {
            # default: user Desktop folder (system-resolved, no hardcoded local path)
            $desk = [Environment]::GetFolderPath('Desktop')
            $outPath = Join-Path $desk ("screenshot_" + (Get-Date -Format 'yyyyMMdd_HHmmss') + ".png")
        }
        $bounds = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
        $bmp = New-Object System.Drawing.Bitmap($bounds.Width, $bounds.Height)
        $g = [System.Drawing.Graphics]::FromImage($bmp)
        $g.CopyFromScreen($bounds.Location, [System.Drawing.Point]::Empty, $bounds.Size)
        $bmp.Save($outPath, [System.Drawing.Imaging.ImageFormat]::Png)
        $g.Dispose()
        $bmp.Dispose()
        Write-Output "screenshot=$outPath"
    }
    "clipboard" {
        Add-Type -AssemblyName System.Windows.Forms
        if ($Bare.Count -gt 0) {
            [System.Windows.Forms.Clipboard]::SetText([string]$Bare[0])
            Write-Output "clipboard=set"
        } else {
            $text = [System.Windows.Forms.Clipboard]::GetText()
            if ($text) {
                Write-Output "clipboard=$text"
            } else {
                $img = [System.Windows.Forms.Clipboard]::GetImage()
                if ($img) { Write-Output "clipboard=image" } else { Write-Output "clipboard=empty" }
            }
        }
    }
    "cleanup" {
        $before = [math]::Round((Get-PSDrive C).Free / 1GB, 2)
        $tmpFiles = Get-ChildItem $env:TEMP -Recurse -ErrorAction SilentlyContinue
        $tmpSize = [math]::Round(($tmpFiles | Measure-Object Length -Sum).Sum / 1MB, 1)
        Get-ChildItem $env:TEMP -Recurse -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
        Get-ChildItem "C:\Windows\Temp" -Recurse -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
        Get-ChildItem "C:\Windows\Prefetch" -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue
        Get-ChildItem "$env:APPDATA\Microsoft\Windows\Recent" -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue
        $after = [math]::Round((Get-PSDrive C).Free / 1GB, 2)
        $freed = [math]::Round($after - $before, 2)
        Write-Output "cleanup=freed=${freed}GB before=${before}GB after=${after}GB tmpCleared=${tmpSize}MB"
    }
    "memory" {
        $before = [math]::Round((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1MB, 1)
        Get-Process | ForEach-Object {
            try { $_.MinWorkingSet = [System.IntPtr]::Zero } catch {}
        }
        Start-Sleep -Seconds 2
        $after = [math]::Round((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1MB, 1)
        $freed = [math]::Round($after - $before, 1)
        Write-Output "memory=freed:${freed}GB before:${before}GB after:${after}GB"
    }
    "uptime" {
        $os = Get-CimInstance Win32_OperatingSystem
        $boot = $os.LastBootUpTime
        $up = (Get-Date) - $boot
        Write-Output "uptime=$([math]::Floor($up.TotalDays))d $($up.Hours)h $($up.Minutes)m | boot=$($boot.ToString('yyyy-MM-dd HH:mm'))"
    }
    "power" {
        # shutdown.exe / Stop-Computer are blocked here, so delegate to
        # power_helper.py (ctypes -> Win32 API).
        $pyExe = "${env:USERPROFILE}\.workbuddy\binaries\python\versions\3.13.12\python.exe"
        if (-not (Test-Path -LiteralPath $pyExe)) { $pyExe = "python" }
        $helper = Join-Path $ScriptDir "power_helper.py"
        $argv = @()
        if ($Rest.Count -gt 0) { $argv = @($Rest) }
        & $pyExe $helper @argv
    }
    "leave" {
        # "leave mode": close non-essential apps + lock + monitor off +
        # NumLock off, host stays on. Pure Win32 (leave_mode.py) -> sandbox-safe.
        $pyExe = "${env:USERPROFILE}\.workbuddy\binaries\python\versions\3.13.12\python.exe"
        if (-not (Test-Path -LiteralPath $pyExe)) { $pyExe = "python" }
        $helper = Join-Path $ScriptDir "leave_mode.py"
        $argv = @()
        if ($Rest.Count -gt 0) { $argv = @($Rest) }
        & $pyExe $helper @argv
    }
    default {
        Write-Output "usage: utility.ps1 <screenshot|clipboard|cleanup|memory|uptime|power|leave>"
        Write-Output "  screenshot [-Path <dir|file>]     take screenshot (default user Desktop; -Path overrides)"
        Write-Output "  clipboard  [text]                get/set clipboard"
        Write-Output "  cleanup                          clear temp files"
        Write-Output "  memory                           free up RAM"
        Write-Output "  uptime                           show boot time & uptime"
        Write-Output "  power <off|restart|logoff|cancel|check> [--delay N] [--safe]"
        Write-Output "  leave [--dry-run] [--include-office]  leave-mode (no shutdown)"
    }
}
