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
#
# The API token is never written into the build: env.js and the JS bundle are
# public. Dashboard requests are trusted because nginx's /story-api/ location
# sets X-Story-Ui-Proxy and backend\.env has STORY_API_TRUST_UI_PROXY=true.
param(
    [string]$BasePath = "/",
    [string]$StoryApiUrl = ""
)

$FrontendDir = "C:\Users\Administrator\Desktop\news-story\frontend"
Set-Location $FrontendDir

# A VITE_STORY_API_TOKEN left in .env (or the shell) would be baked into the bundle.
if ((Test-Path "$FrontendDir\.env") -and (Select-String -Path "$FrontendDir\.env" -Pattern '^VITE_STORY_API_TOKEN=.+' -Quiet)) {
    Write-Error "frontend\.env still sets VITE_STORY_API_TOKEN; remove it before building."
    exit 1
}
Remove-Item Env:VITE_STORY_API_TOKEN -ErrorAction SilentlyContinue

$env:VITE_BASE_PATH = $BasePath
npm run build
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$envJs = @"
window.__ENV__ = {
  STORY_API_URL: '$StoryApiUrl',
  BASE_PATH: '$($BasePath.TrimEnd('/'))',
}
"@
Set-Content -Path "$FrontendDir\dist\env.js" -Value $envJs -Encoding utf8

Write-Host "Built with base='$BasePath', dist/env.js patched (STORY_API_URL='$StoryApiUrl', BASE_PATH='$($BasePath.TrimEnd('/'))')."
