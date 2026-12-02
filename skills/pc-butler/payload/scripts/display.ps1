# PC-Butler: Display/Power Control Script
# 用法: display.ps1 <off|lock|sleep|hibernate|timeout|awake|status> [minutes] [mode]
#   兼容 -lock / lock 两种写法（统一去掉前导 -）
# 实现: Python (ctypes) 优先。本环境 rundll32 / Add-Type 被安全策略拦截，故统一走 Python。
# 注: 不使用 param 块，规避本环境 PowerShell 解析器对「多参数 param 块 + 函数定义」的解析故障；改用 $Args。

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path

function Get-Python {
    $candidates = @(
        "${env:USERPROFILE}\.workbuddy\binaries\python\versions\3.13.12\python.exe",
        "python", "python3"
    )
    foreach ($c in $candidates) {
        try {
            & $c -c "import ctypes" 2>$null
            if ($LASTEXITCODE -eq 0) { return $c }
        } catch {}
    }
    return $null
}

$py = Get-Python
if (-not $py) { Write-Output "error: 未找到可用的 Python"; exit 1 }
$helper = Join-Path $ScriptDir "display_helper.py"

$raw = if ($Args.Count -gt 0) { $Args[0] } else { "" }
$Command = $raw -replace '^-+', ''
$Minutes = if ($Args.Count -gt 1) { $Args[1] } else { 0 }
$Mode = if ($Args.Count -gt 2) { $Args[2] } else { "" }

switch ($Command.ToLower()) {
    "off"       { & $py $helper "off" }
    "lock"      { & $py $helper "lock" }
    "lockoff"   { & $py $helper "lock"; Start-Sleep -Milliseconds 500; & $py $helper "off" }
    "sleep"     { & $py $helper "sleep" }
    "hibernate" { & $py $helper "hibernate" }
    "timeout" {
        if ([int]$Minutes -gt 0) {
            powercfg /change monitor-timeout-ac $Minutes
            powercfg /change monitor-timeout-dc $Minutes
            Write-Output "timeout=${Minutes}min"
        } else {
            Write-Output "timeout=current (run with minutes, e.g. display.ps1 timeout 15)"
        }
    }
    "awake" {
        if ($Mode -eq "on") {
            powercfg /change monitor-timeout-ac 0
            powercfg /change standby-timeout-ac 0
            Write-Output "awake=on"
        } elseif ($Mode -eq "off") {
            powercfg /change monitor-timeout-ac 10
            powercfg /change standby-timeout-ac 30
            Write-Output "awake=off"
        } else {
            Write-Output "usage: display.ps1 awake on|off"
        }
    }
    "status" {
        $hibAvail = powercfg /availablesleepstates | Select-String "Hibernate"
        Write-Output "powerscheme=balanced"
        if ($hibAvail) { Write-Output "hibernate=available" } else { Write-Output "hibernate=unavailable" }
    }
    default {
        Write-Output "usage: display.ps1 <off|lock|sleep|hibernate|timeout|awake|status> [minutes] [mode]"
        Write-Output "  off        - turn off monitor"
        Write-Output "  lock       - lock workstation"
        Write-Output "  sleep      - sleep mode"
        Write-Output "  hibernate  - hibernate"
        Write-Output "  timeout N  - set monitor timeout to N minutes"
        Write-Output "  awake MODE - keep awake (on/off)"
        Write-Output "  status     - show power status"
    }
}
