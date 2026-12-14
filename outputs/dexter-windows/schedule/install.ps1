# Register only. Enabling delivery requires the separate gate after retiring earlier jobs.
$ErrorActionPreference='Stop'
$root=(Resolve-Path (Join-Path $PSScriptRoot '../../..')).Path
$name='Dexter-GigaChat'
$plan=Get-Content -Raw -Encoding UTF8 (Join-Path $root 'work/schedule-plan.json') | ConvertFrom-Json
$user=[Security.Principal.WindowsIdentity]::GetCurrent()
$principal=New-ScheduledTaskPrincipal -UserId $user.Name -LogonType Interactive -RunLevel Limited
$action=New-ScheduledTaskAction -Execute (Join-Path $root 'work/dexter-client-env/Scripts/pythonw.exe') -WorkingDirectory $root -Argument ('-B -X utf8 "'+(Join-Path $PSScriptRoot 'job.py')+'" scheduled')
$settings=New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 20)
$triggers=@()
foreach ($item in ($plan.PSObject.Properties | Sort-Object Name)) {
    $dt=[DateTimeOffset]::ParseExact(($item.Name+' '+$item.Value.at+' +03:00'),'yyyy-MM-dd HH:mm zzz',[Globalization.CultureInfo]::InvariantCulture)
    $end=$dt.Date.AddDays(1)
    $trigger=New-ScheduledTaskTrigger -Once -At $dt.LocalDateTime -RepetitionInterval (New-TimeSpan -Minutes 5) -RepetitionDuration ($end-$dt.DateTime)
    $trigger.EndBoundary=$end.ToString('yyyy-MM-ddTHH:mm:ss')+'+03:00'
    $triggers+=$trigger
}
$logon=New-ScheduledTaskTrigger -AtLogOn -User $user.Name
$unlock=New-CimInstance -CimClass (Get-CimClass -Namespace 'Root/Microsoft/Windows/TaskScheduler' -ClassName MSFT_TaskSessionStateChangeTrigger) -ClientOnly -Property @{StateChange=[uint32]8;UserId=$user.Name;Enabled=$true}
$resume=New-CimInstance -CimClass (Get-CimClass -Namespace 'Root/Microsoft/Windows/TaskScheduler' -ClassName MSFT_TaskEventTrigger) -ClientOnly -Property @{Enabled=$true;Subscription="<QueryList><Query Id='0' Path='System'><Select Path='System'>*[System[Provider[@Name='Microsoft-Windows-Power-Troubleshooter'] and EventID=1]]</Select></Query></QueryList>"}
foreach($extra in @($logon,$unlock,$resume)){
    $extra.EndBoundary=$end.ToString('yyyy-MM-ddTHH:mm:ss')+'+03:00'
    $triggers+=$extra
}
if(Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue){throw 'Task already exists'}
Register-ScheduledTask -TaskName $name -Trigger $triggers -Action $action -Principal $principal -Settings $settings -Description 'GigaChat via Dexter. One verified conversation per due Moscow day. No production delivery without work/schedule-state/enabled.'
