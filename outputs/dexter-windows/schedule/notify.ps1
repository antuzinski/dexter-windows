param([string]$Day,[string]$Message,[switch]$CheckOnly)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$notice=New-Object System.Windows.Forms.NotifyIcon
try {
    $notice.Icon=[Drawing.SystemIcons]::Warning
    if ($CheckOnly) {return}
    $notice.Visible=$true
    $notice.ShowBalloonTip(10000,"Dexter / GigaChat / $Day",$message,[System.Windows.Forms.ToolTipIcon]::Warning)
    Start-Sleep -Seconds 12
} finally {
    $notice.Dispose()
}
