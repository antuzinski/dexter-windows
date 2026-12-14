param([int]$ReplacePid = 0)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '../../..')).Path
$server = (Resolve-Path (Join-Path $PSScriptRoot '../serve_local.py')).Path
function Get-DexterListener {
    $items = @(Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue)
    if (!$items.Count) {return 0}
    if ($items.Count -ne 1 -or $items[0].LocalAddress -ne '127.0.0.1') {throw 'Unexpected listener'}
    $process = Get-CimInstance Win32_Process -Filter "ProcessId=$($items[0].OwningProcess)"
    if (!$process.CommandLine.Contains($server) -or !$process.CommandLine.Contains((Join-Path $root 'work\dexter-model'))) {
        throw 'Not the project server'
    }
    return $process.ProcessId
}
$listener = Get-DexterListener
if ($ReplacePid -gt 0 -and $listener -eq $ReplacePid) {
    if (Get-NetTCPConnection -LocalPort 8765 -State Established -ErrorAction SilentlyContinue) {throw 'In use'}
    if ((Get-DexterListener) -ne $listener) {throw 'Server changed'}
    Stop-Process -Id $listener
    Start-Sleep -Seconds 2
    $listener = Get-DexterListener
}
if (!$listener) {
    & (Join-Path $PSScriptRoot '../start-dexter.ps1') | Out-Null
    $end = (Get-Date).AddSeconds(210)
    do {
        Start-Sleep -Seconds 2
        $listener = Get-DexterListener
    } until ($listener -or (Get-Date) -ge $end)
}
if (!$listener) {throw 'Dexter did not start'}
Write-Output $listener
