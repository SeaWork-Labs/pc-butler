# PC-Butler: App Control Script
param(
    [Parameter(Position=0)]
    [string]$Command = "",
    [string]$Name = "",
    [string]$Path = "",
    [string]$Ext = ""
)

switch ($Command.ToLower()) {
    "open" {
        if ($Path) {
            Start-Process $Path
            Write-Output "app=opened path=$Path"
        } elseif ($Name) {
            $found = Get-StartApp $Name -ErrorAction SilentlyContinue
            if ($found) {
                Start-Process $found.AppID
                Write-Output "app=opened name=$Name"
            } else {
                # Try common paths
                $searches = @(
                    "C:\Program Files",
                    "C:\Program Files (x86)",
                    "${env:LOCALAPPDATA}\Programs",
                    "${env:LOCALAPPDATA}\Microsoft\WindowsApps"
                )
                $exe = Get-ChildItem $searches -Filter "$Name.exe" -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
                if ($exe) {
                    Start-Process $exe.FullName
                    Write-Output "app=opened name=$Name path=$($exe.FullName)"
                } else {
                    # Fallback: try shell execute
                    try {
                        Start-Process $Name -ErrorAction Stop
                        Write-Output "app=opened name=$Name (shell)"
                    } catch {
                        Write-Output "error: app not found - $Name"
                    }
                }
            }
        } else {
            Write-Output "usage: app.ps1 open -Name <name> [-Path <path>]"
        }
    }
    "close" {
        if ($Name) {
            $procs = Get-Process -Name $Name -ErrorAction SilentlyContinue
            if ($procs) {
                $procs | Stop-Process -Force
                Write-Output "app=closed name=$Name count=$($procs.Count)"
            } else {
                # Try window title match
                $wmi = Get-CimInstance Win32_Process | Where-Object { $_.Name -like "*$Name*" }
                if ($wmi) {
                    $wmi | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
                    Write-Output "app=closed name=$Name (fuzzy) count=$($wmi.Count)"
                } else {
                    Write-Output "warning: no process found - $Name"
                }
            }
        } else {
            Write-Output "usage: app.ps1 close -Name <name>"
        }
    }
    "list" {
        $top = Get-Process | Where-Object { $_.MainWindowTitle -ne "" } | Select-Object ProcessName, MainWindowTitle, Id, @{N='CPU';E={$_.CPU}}, @{N='MemMB';E={[math]::Round($_.WorkingSet64/1MB)}} | Sort-Object MemMB -Descending
        foreach ($p in $top) {
            Write-Output "app=$($p.ProcessName) title=$($p.MainWindowTitle) pid=$($p.Id) mem=$($p.MemMB)MB"
        }
        if (-not $top) { Write-Output "no windowed apps" }
    }
    "kill" {
        if ($Name) {
            $procs = Get-Process -Name $Name -ErrorAction SilentlyContinue
            if ($procs) {
                $procs | Stop-Process -Force
                Write-Output "app=killed name=$Name"
            } else {
                Write-Output "warning: no process found - $Name"
            }
        } else {
            Write-Output "usage: app.ps1 kill -Name <name>"
        }
    }
    "focus" {
        if ($Name) {
            $proc = Get-Process -Name $Name -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowTitle -ne "" } | Select-Object -First 1
            if ($proc) {
                Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public class WindowHelper {
    [DllImport("user32.dll")]
    public static extern bool SetForegroundWindow(IntPtr hWnd);
    [DllImport("user32.dll")]
    public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
}
"@ -ErrorAction SilentlyContinue
                [WindowHelper]::ShowWindow($proc.MainWindowHandle, 9) # SW_RESTORE
                [WindowHelper]::SetForegroundWindow($proc.MainWindowHandle)
                Write-Output "app=focused name=$Name"
            } else {
                Write-Output "warning: no windowed process found - $Name"
            }
        } else {
            Write-Output "usage: app.ps1 focus -Name <name>"
        }
    }
    default {
        Write-Output "usage: app.ps1 <open|close|list|kill|focus>"
        Write-Output "  open  -Name <name> [-Path <path>]  launch app"
        Write-Output "  close -Name <name>                 close gracefully"
        Write-Output "  list                              list windowed apps"
        Write-Output "  kill  -Name <name>                 force kill"
        Write-Output "  focus -Name <name>                 bring to front"
    }
}
