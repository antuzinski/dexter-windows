[CmdletBinding()]
param(
    [string]$Device = 'xpu:0'
)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$work = Join-Path $root 'work'
$python = Join-Path $work 'dexter-env/Scripts/python.exe'
$model = Join-Path $work 'dexter-model'
$community = Join-Path $work 'dexter-community'
$launcher = Join-Path $PSScriptRoot 'serve_local.py'
$checkpoint = Get-Item -LiteralPath (Join-Path $model 'pretrained_model/model.safetensors')
if ($checkpoint.Length -ne 4433456944) {
    throw 'The verified Dexter-1 checkpoint is missing or incomplete.'
}

if (Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue) {
    throw 'Port 8765 is already in use.'
}

$runtime = Join-Path $work 'dexter-xpu'
$process = Start-Process -FilePath $python -WindowStyle Hidden -PassThru `
    -ArgumentList ('-u "{0}" "{1}" --device {2} --community-port "{3}" --xpu-runtime "{4}"' -f $launcher, $model, $Device, $community, $runtime) `
    -WorkingDirectory $root `
    -RedirectStandardOutput (Join-Path $work 'dexter-server.stdout.log') `
    -RedirectStandardError (Join-Path $work 'dexter-server.stderr.log')
Write-Output "Dexter server starting (PID $($process.Id))."
