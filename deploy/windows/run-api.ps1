# Production entrypoint for NSSM: runs this checkout's story_intelligence
# API. Port 8003 avoids colliding with vimo-ai (8001 by convention) and any
# older story-api instance on 8000/8002 -- see deploy/windows/README.md for
# the full picture of what runs where on a given host.
$ProjectDir = "C:\Users\Administrator\Desktop\news-story\backend"
Set-Location $ProjectDir

& "$PSScriptRoot\load-env.ps1"

& "$ProjectDir\.venv\Scripts\python.exe" -m uvicorn api.app:app --host 127.0.0.1 --port 8003
