# PC-Butler: 屏幕亮度控制脚本
# 用法: brightness.ps1 [-Get] [-Set <0-100>] [-Up <1-100>] [-Down <1-100>]
# 注意：仅支持笔记本内置屏幕（WmiMonitorBrightness），台式机/外接显示器需用 DDC/CI

param(
    [switch]$Get,
    [int]$Set = -1,
    [int]$Up = 0,
    [int]$Down = 0
)

function Get-Brightness {
    try {
        $b = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness -ErrorAction Stop
        return $b.CurrentBrightness
    } catch {
        return -1
    }
}

function Set-Brightness([int]$level) {
    $level = [math]::Max(0, [math]::Min(100, $level))
    try {
        # 方法1：WMI（笔记本内置屏）
        $instance = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods -ErrorAction Stop
        Invoke-CimMethod -InputObject $instance -MethodName WmiSetBrightness -Arguments @{ Brightness = $level; Timeout = 5 } -ErrorAction Stop
        return $level
    } catch {
        # 方法2：尝试 powercfg（有限支持）
        Write-Output "error: WMI亮度控制不可用（可能为台式机/外接显示器）"
        return -1
    }
}

# 执行
if ($Get) {
    $current = Get-Brightness
    if ($current -ge 0) {
        Write-Output "brightness=$current"
    } else {
        Write-Output "error: 无法读取亮度（可能为台式机/外接显示器）"
    }
}
elseif ($Set -ge 0 -and $Set -le 100) {
    $result = Set-Brightness $Set
    if ($result -ge 0) {
        Write-Output "brightness=$result"
    }
}
elseif ($Up -gt 0) {
    $current = Get-Brightness
    if ($current -ge 0) {
        $newVal = [math]::Min(100, $current + $Up)
        $result = Set-Brightness $newVal
        if ($result -ge 0) { Write-Output "brightness=$result" }
    } else {
        Write-Output "error: 无法读取当前亮度"
    }
}
elseif ($Down -gt 0) {
    $current = Get-Brightness
    if ($current -ge 0) {
        $newVal = [math]::Max(0, $current - $Down)
        $result = Set-Brightness $newVal
        if ($result -ge 0) { Write-Output "brightness=$result" }
    } else {
        Write-Output "error: 无法读取当前亮度"
    }
}
else {
    Write-Output "用法: brightness.ps1 [-Get] [-Set 0-100] [-Up 1-100] [-Down 1-100]"
}
