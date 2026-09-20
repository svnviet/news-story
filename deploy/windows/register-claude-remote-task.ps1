# Registers (or replaces) the scheduled task that keeps a Claude Code Remote
# Control session running. Run from an elevated PowerShell:
#   .\register-claude-remote-task.ps1            # register
#   .\register-claude-remote-task.ps1 -Remove    # unregister
#
# Triggers: at system startup, plus at logon as a fallback in case the startup
# run could not authenticate. IgnoreNew keeps the two from running twice.
param([switch]$Remove)

$TaskName = "news-story-claude-remote"

if ($Remove) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    return
}

$Script = Join-Path $PSScriptRoot "run-claude-remote.ps1"
$Action = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$Script`""
$Triggers = @(
    New-ScheduledTaskTrigger -AtStartup
    New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
)
# S4U: runs as this user whether or not they are logged on, without storing a password.
$Principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" `
    -LogonType S4U -RunLevel Limited
$Settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew `
    -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -StartWhenAvailable `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Triggers `
    -Principal $Principal -Settings $Settings -Force
