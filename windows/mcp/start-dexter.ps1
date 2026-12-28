[CmdletBinding()]
param(
    [string]$Device = $env:DEXTER_DEVICE
)

$ErrorActionPreference = 'Stop'
if (!$Device) { $Device = 'cpu' }
$root = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$version = (Get-Content (Join-Path $root 'versions.json') -Raw | ConvertFrom-Json).dexter.tag.Substring(1)
$work = Join-Path $root 'work'
$python = Join-Path $work 'dexter-env/Scripts/python.exe'
$model = Join-Path $work 'dexter-model'
$community = Join-Path $work 'dexter-community'
$launcher = Join-Path $PSScriptRoot 'serve_local.py'
$checkpoint = Get-Item -LiteralPath (Join-Path $model 'pretrained_model/model.safetensors')
if ($checkpoint.Length -ne 4433456944) {
    throw 'The verified Dexter-1 checkpoint is missing or incomplete.'
}

$mutex = [Threading.Mutex]::new($false,'Local\DexterWindowsLocalLaunch')
if (!$mutex.WaitOne(12000)) {throw 'Another Dexter launch is pending.'}
try {
    $servers = @(Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object {
        $_.CommandLine -match 'serve_local\.py' -and $_.CommandLine -match [regex]::Escape($launcher)
    })
    $listener = Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue
    if ($listener) {
        if ($listener.OwningProcess -notin $servers.ProcessId -or $listener.LocalAddress -ne '127.0.0.1') {throw 'Unknown listener on 8765'}
        if ((Get-Content (Join-Path $work 'dexter-server.stdout.log') -First 1) -notmatch ("^Dexter " + [regex]::Escape($version) + " ")) {throw 'Unexpected Dexter version'}
        Write-Output 'ready'
        return
    }
    if ($servers.Count) {Write-Output 'starting';return}
$runtime = Join-Path $work 'dexter-xpu'
$process = Start-Process -FilePath $python -WindowStyle Hidden -PassThru `
    -ArgumentList ('-u "{0}" "{1}" --device {2} --community-port "{3}" --xpu-runtime "{4}"' -f $launcher, $model, $Device, $community, $runtime) `
    -WorkingDirectory $root `
    -RedirectStandardOutput (Join-Path $work 'dexter-server.stdout.log') `
    -RedirectStandardError (Join-Path $work 'dexter-server.stderr.log')
    Write-Output 'starting'
} finally {
    $mutex.ReleaseMutex()
    $mutex.Dispose()
}
