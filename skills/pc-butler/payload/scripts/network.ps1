# PC-Butler: Network Control Script
param(
    [Parameter(Position=0)]
    [string]$Command = "",
    [string]$Name = "",
    [switch]$On,
    [switch]$Off
)

switch ($Command.ToLower()) {
    "wifi" {
        $adapter = Get-NetAdapter -Name "*Wi-Fi*" -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $adapter) {
            $adapter = Get-NetAdapter -Name "*WLAN*" -ErrorAction SilentlyContinue | Select-Object -First 1
        }
        if ($On) {
            if ($adapter) { Enable-NetAdapter -Name $adapter.Name -Confirm:$false; Write-Output "wifi=on" }
            else { Write-Output "error: no wifi adapter found" }
        }
        elseif ($Off) {
            if ($adapter) { Disable-NetAdapter -Name $adapter.Name -Confirm:$false; Write-Output "wifi=off" }
            else { Write-Output "error: no wifi adapter found" }
        }
        else {
            if ($adapter) { Write-Output "wifi=$($adapter.Status) adapter=$($adapter.Name)" }
            else { Write-Output "wifi=not_found" }
        }
    }
    "bluetooth" {
        $bt = Get-NetAdapter -Name "*Bluetooth*" -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($On) {
            if ($bt) { Enable-NetAdapter -Name $bt.Name -Confirm:$false; Write-Output "bluetooth=on" }
            else {
                # Try via service
                Get-Service bthserv -ErrorAction SilentlyContinue | Set-Service -StartupType Automatic
                Start-Service bthserv -ErrorAction SilentlyContinue
                Write-Output "bluetooth=on (via service)"
            }
        }
        elseif ($Off) {
            if ($bt) { Disable-NetAdapter -Name $bt.Name -Confirm:$false; Write-Output "bluetooth=off" }
            else { Stop-Service bthserv -Force -ErrorAction SilentlyContinue; Write-Output "bluetooth=off (via service)" }
        }
        else {
            if ($bt) { Write-Output "bluetooth=$($bt.Status)" }
            else { $svc = Get-Service bthserv -ErrorAction SilentlyContinue; Write-Output "bluetooth=service:$($svc.Status)" }
        }
    }
    "hotspot" {
        if ($On) {
            # Check if hosted network is supported
            $netsh = netsh wlan show hostednetwork 2>&1
            $supported = $netsh | Select-String "Supported"
            if ($supported -match "Yes") {
                netsh wlan start hostednetwork 2>&1 | Out-Null
                Write-Output "hotspot=on"
            } else {
                Write-Output "error: hosted network not supported, try Mobile Hotspot in Settings"
            }
        }
        elseif ($Off) {
            netsh wlan stop hostednetwork 2>&1 | Out-Null
            Write-Output "hotspot=off"
        }
        else {
            $netsh = netsh wlan show hostednetwork 2>&1
            $status = ($netsh | Select-String "Status" | Select-Object -First 1) -replace ".*:\s*",""
            Write-Output "hotspot=$status"
        }
    }
    "ip" {
        $adapters = Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway -ne $null }
        foreach ($a in $adapters) {
            $ip = $a.IPv4Address.IPAddress
            $gw = $a.IPv4DefaultGateway.NextHop
            $dns = ($a.DNSServer | Where-Object { $_.AddressFamily -eq 2 }) -join ","
            Write-Output "adapter=$($a.InterfaceAlias) ip=$ip gateway=$gw dns=$dns"
        }
    }
    "speed" {
        # Quick speed test via downloading a small file
        try {
            $sw = [System.Diagnostics.Stopwatch]::StartNew()
            $tmp = "$env:TEMP\speedtest_$(Get-Random).bin"
            Invoke-WebRequest -Uri "https://speed.cloudflare.com/__down?bytes=1000000" -OutFile $tmp -UseBasicParsing -ErrorAction Stop
            $sw.Stop()
            $size = (Get-Item $tmp).Length
            $mbps = [math]::Round(($size * 8) / ($sw.ElapsedMilliseconds / 1000) / 1MB, 1)
            Remove-Item $tmp -Force -ErrorAction SilentlyContinue
            Write-Output "speed=${mbps}Mbps size=$($size/1KB)KB time=$($sw.ElapsedMilliseconds)ms"
        } catch {
            Write-Output "error: speed test failed - $($_.Exception.Message)"
        }
    }
    "connections" {
        $conns = Get-NetTCPConnection -State Established -ErrorAction SilentlyContinue | Select-Object LocalPort, RemoteAddress, RemotePort, OwningProcess | Sort-Object RemoteAddress
        foreach ($c in $conns) {
            $proc = (Get-Process -Id $c.OwningProcess -ErrorAction SilentlyContinue).ProcessName
            Write-Output "conn=$($c.RemoteAddress):$($c.RemotePort) local=:$($c.LocalPort) proc=$proc"
        }
        if (-not $conns) { Write-Output "no established connections" }
    }
    default {
        Write-Output "usage: network.ps1 <wifi|bluetooth|hotspot|ip|speed|connections>"
        Write-Output "  wifi         [-On|-Off]  toggle wifi"
        Write-Output "  bluetooth    [-On|-Off]  toggle bluetooth"
        Write-Output "  hotspot      [-On|-Off]  toggle mobile hotspot"
        Write-Output "  ip                      show IP config"
        Write-Output "  speed                   quick speed test"
        Write-Output "  connections             show established TCP connections"
    }
}
