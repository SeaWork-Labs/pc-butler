param(
    [switch]$Get,
    [int]$Set = -1
)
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
Write-Host "D ok"
