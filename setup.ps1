[CmdletBinding()]
param([switch]$WithServer, [switch]$NoUpdates)
$ErrorActionPreference='Stop'
function Invoke-Checked {
    param([string]$Exe,[string[]]$Arguments)
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) {throw "$Exe failed with code $LASTEXITCODE"}
}
Push-Location $PSScriptRoot
try {
    Invoke-Checked py @('-3.13','-m','venv','work/dexter-client-env')
    $client = (Resolve-Path work/dexter-client-env/Scripts/python.exe).Path
    Invoke-Checked $client @('-m','pip','install','-r','windows/requirements.txt')
    $params = @('scripts/setup.py')
    if ($WithServer) {$params += '--with-server'}
    Invoke-Checked $client $params
    if (!$env:DEXTERITY_CHROME -and !(Test-Path 'work/chrome-win64/chrome.exe') -and !(Test-Path "$env:LOCALAPPDATA/ms-playwright/chromium-*/chrome-win64/chrome.exe")) {
        Write-Warning 'Place Chrome for Testing in work/chrome-win64 or set DEXTERITY_CHROME before opening browser sessions.'
    }
    if ($NoUpdates) {New-Item work/updates.disabled -ItemType File -Force | Out-Null}
    elseif (!(Test-Path work/updates.disabled)) {& $client scripts/updates.py --stage}
    Write-Output "MCP command: $client"
    Write-Output "MCP argument: $PSScriptRoot\windows\mcp\dexter_windows.py"
} finally {Pop-Location}
