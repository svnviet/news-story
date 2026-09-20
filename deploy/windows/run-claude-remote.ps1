# Entrypoint for the "news-story-claude-remote" scheduled task: starts a Claude
# Code Remote Control server in this checkout so the session is reachable from
# claude.ai/code or the mobile app without anyone logging on to start it.
# Register/unregister with register-claude-remote-task.ps1.
$RepoDir = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$LogDir = Join-Path $RepoDir "backend\logs"
New-Item -ItemType Directory -Force $LogDir | Out-Null
Set-Location $RepoDir

$Claude = Join-Path $env:APPDATA "npm\claude.cmd"
& $Claude remote-control --name "news-story" --spawn same-dir *>> (Join-Path $LogDir "claude-remote.log")
