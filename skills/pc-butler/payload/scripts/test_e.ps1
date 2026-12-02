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
$py = Get-PythonForVolume
if (-not $py) { Write-Output "error: 未找到带 pycaw 的 Python"; exit 1 }
$helper = Join-Path $ScriptDir "volume_helper.py"

if ($Get) {
    & $py $helper "get"
}
elseif ($Set -ge 0 -and $Set -le 100) {
    & $py $helper "set" $Set
}
else {
    Write-Output "usage"
}
