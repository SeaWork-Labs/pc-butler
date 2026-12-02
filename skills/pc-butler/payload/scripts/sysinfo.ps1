# PC-Butler: System Info Script
param(
    [switch]$Battery,
    [switch]$Disk,
    [switch]$Memory,
    [switch]$Network,
    [switch]$All
)

if (-not ($Battery -or $Disk -or $Memory -or $Network -or $All)) { $All = $true }

if ($All -or $Battery) {
    $b = Get-CimInstance -ClassName Win32_Battery -ErrorAction SilentlyContinue
    if ($b) {
        $status = switch ($b.BatteryStatus) {
            1 { "discharging" } 2 { "AC" } 3 { "charging" } 4 { "low" } default { "unknown" }
        }
        Write-Output "battery=$($b.EstimatedChargeRemaining)% status=$status"
    } else {
        Write-Output "battery=desktop"
    }
}

if ($All -or $Disk) {
    $disks = Get-CimInstance -ClassName Win32_LogicalDisk -Filter "DriveType=3"
    foreach ($d in $disks) {
        $free = [math]::Round($d.FreeSpace / 1GB, 1)
        $total = [math]::Round($d.Size / 1GB, 1)
        $pct = [math]::Round($d.FreeSpace / $d.Size * 100)
        Write-Output "disk=$($d.DeviceID) free=${free}GB total=${total}GB pct=${pct}%"
    }
}

if ($All -or $Memory) {
    $os = Get-CimInstance -ClassName Win32_OperatingSystem
    $freeMem = [math]::Round($os.FreePhysicalMemory / 1MB, 1)
    $totalMem = [math]::Round($os.TotalVisibleMemorySize / 1MB, 1)
    $pct = [math]::Round($os.FreePhysicalMemory / $os.TotalVisibleMemorySize * 100)
    Write-Output "memory=free:${freeMem}GB total:${totalMem}GB available:${pct}%"
}

if ($All -or $Network) {
    $net = Get-CimInstance -ClassName Win32_NetworkAdapter -Filter "NetConnectionStatus=2" -ErrorAction SilentlyContinue
    foreach ($n in $net) { Write-Output "network=$($n.Name)" }
}

if ($All) {
    $cpu = Get-CimInstance -ClassName Win32_Processor -ErrorAction SilentlyContinue
    if ($cpu) { Write-Output "cpu=$($cpu.Name.Trim()) load=$($cpu.LoadPercentage)%" }
}
