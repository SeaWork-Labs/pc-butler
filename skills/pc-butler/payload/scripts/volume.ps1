# PC-Butler: 音量控制脚本
# 用法: volume.ps1 [get|set|mute|unmute|up|down] [value]
#   兼容 -Mute / mute 两种写法（统一去掉前导 -）
# 实现: Python (pycaw) 优先。本环境 Add-Type / rundll32 被安全策略拦截，故统一走 Python。
# 注: 不使用 param 块，规避本环境 PowerShell 解析器对「多参数 param 块 + 函数定义」的解析故障；改用 $Args。

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path

function Get-PythonForVolume {
    $candidates = @(
        "${env:USERPROFILE}\.workbuddy\binaries\python\versions\3.13.12\python.exe",
        "python", "python3"
    )
    foreach ($c in $candidates) {
        try {
            & $c -c "import pycaw" 2>$null
            if ($LASTEXITCODE -eq 0) { return $c }
        } catch {}
    }
    return $null
}

$py = Get-PythonForVolume
if (-not $py) { Write-Output "error: 未找到带 pycaw 的 Python"; exit 1 }
$helper = Join-Path $ScriptDir "volume_helper.py"

$raw = if ($Args.Count -gt 0) { $Args[0] } else { "get" }
$Action = $raw -replace '^-+', ''
$Value = if ($Args.Count -gt 1) { $Args[1] } else { -1 }

switch ($Action.ToLower()) {
    "get" {
        & $py $helper "get"
    }
    "set" {
        if ([int]$Value -ge 0 -and [int]$Value -le 100) {
            & $py $helper "set" $Value
        } else {
            Write-Output "error: 值需在 0-100"
        }
    }
    "mute" {
        & $py $helper "mute"
    }
    "unmute" {
        & $py $helper "unmute"
    }
    "up" {
        $v = if ([int]$Value -gt 0) { $Value } else { 10 }
        & $py $helper "up" $v
    }
    "down" {
        $v = if ([int]$Value -gt 0) { $Value } else { 10 }
        & $py $helper "down" $v
    }
    default {
        Write-Output "usage: volume.ps1 [get|set|mute|unmute|up|down] [value]"
    }
}
