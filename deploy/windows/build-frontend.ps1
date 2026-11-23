# Builds the frontend for a reverse-proxy path-prefixed deployment (e.g.
# served at http://host/news-story/ instead of the domain root) and patches
# the runtime config into the build output. See deploy/windows/README.md
# for why this is two separate steps (build-time base path vs runtime
# STORY_API_URL/BASE_PATH) and why the patched values live only in
# dist/env.js, never committed to frontend/public/env.js.
#
# Run this from PowerShell, not Git Bash -- MSYS's path translation mangles
# a leading-slash env var value like "/news-story/" into a Windows path
# before Vite ever sees it (e.g. "/Program Files/Git/news-story/").
#
# Usage:
#   .\deploy\windows\build-frontend.ps1 -BasePath "/news-story/" -StoryApiUrl "/story-api"
# For a root deployment (no path prefix), just omit both params.
# -StoryApiToken defaults to the STORY_API_TOKEN environment variable (process,
# then user scope), so a rebuild keeps the dashboard authenticated.
param(
    [string]$BasePath = "/",
    [string]$StoryApiUrl = "",
    [string]$StoryApiToken = ""
)

# The token the running story-api actually uses lives in backend\.env; a stale
# STORY_API_TOKEN left in the shell/user environment once shipped a dead token
# into dist/env.js, so that file wins over the environment variables.
if (-not $StoryApiToken) {
    $backendEnv = "C:\Users\Administrator\Desktop\news-story\backend\.env"
    if (Test-Path $backendEnv) {
        $line = Get-Content $backendEnv | Where-Object { $_ -match '^STORY_API_TOKEN=' } | Select-Object -First 1
        if ($line) { $StoryApiToken = ($line -replace '^STORY_API_TOKEN=', '').Trim() }
    }
}
if (-not $StoryApiToken) {
    $StoryApiToken = $env:STORY_API_TOKEN
}
if (-not $StoryApiToken) {
    $StoryApiToken = [Environment]::GetEnvironmentVariable("STORY_API_TOKEN", "User")
}

$FrontendDir = "C:\Users\Administrator\Desktop\news-story\frontend"
Set-Location $FrontendDir

$env:VITE_BASE_PATH = $BasePath
npm run build
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$envJs = @"
window.__ENV__ = {
  STORY_API_URL: '$StoryApiUrl',
  STORY_API_TOKEN: '$StoryApiToken',
  BASE_PATH: '$($BasePath.TrimEnd('/'))',
}
"@
Set-Content -Path "$FrontendDir\dist\env.js" -Value $envJs -Encoding utf8

Write-Host "Built with base='$BasePath', dist/env.js patched (STORY_API_URL='$StoryApiUrl', BASE_PATH='$($BasePath.TrimEnd('/'))')."
